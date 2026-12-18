"""Explicitly authorized Blender Text procedures for individual image targets."""
from hashlib import sha256

import bpy
from bpy.props import StringProperty

if __package__:
    from .targets import bind
else:
    from targets import bind


def script_digest(image):
    text = image.ts_bake_script
    if not text:
        raise ValueError(f"{image.name}: choose a bake script")
    if text.library or text.filepath or text.use_module:
        raise ValueError(f"{text.name}: use a local, internal Text with Register disabled")
    return sha256((text.name + '\0' + text.as_string()).encode()).hexdigest()


def scripts_for(images):
    return {i.name: script_digest(i) for i in images if i.ts_pass == 'CUSTOM'}


class ScriptContext:
    """A fresh output image and the configured set's native Blender data."""

    def __init__(self, target, output):
        self.image = output
        self.source = target.image
        self.receivers = target.receivers
        self.materials = target.materials
        self.uv_layer = target.uv_layer
        self._target = target

    def prepare(self, *, select=True, contributors=True):
        """Optionally bind this output for a synchronous native image bake."""
        return bind(self._target, self.image, select, contributors)


def run(target, output, approved_digest):
    # The worker opens a saved copy. Never run different text from what was
    # approved in the live session, even if the file changed on disk.
    if not approved_digest or script_digest(target.image) != approved_digest:
        raise ValueError("Bake script was not approved or changed. Review and save it again")
    text = target.image.ts_bake_script
    namespace = {'__name__': '__texture_sets_bake__'}
    try:
        exec(compile(text.as_string(), text.name, 'exec'), namespace)
        if not callable(namespace.get('bake')):
            raise ValueError("Define bake(context)")
        namespace['bake'](ScriptContext(target, output))
        if not output.is_dirty:
            raise ValueError("No pixels written to context.image")
    except Exception as exc:
        raise ValueError(f"{text.name}: {exc}") from exc


class TS_OT_open_script(bpy.types.Operator):
    bl_idname = "texture_sets.open_script"
    bl_label = "Open Bake Script"
    image_name: StringProperty(options={'SKIP_SAVE'})

    def execute(self, context):
        image = bpy.data.images.get(self.image_name)
        if not image or not image.ts_bake_script or not context.area:
            return {'CANCELLED'}
        area = next((a for a in context.screen.areas if a.type == 'TEXT_EDITOR'), context.area)
        area.type = 'TEXT_EDITOR'
        area.spaces.active.text = image.ts_bake_script
        return {'FINISHED'}
