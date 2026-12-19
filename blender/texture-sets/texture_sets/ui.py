"""Browse all texture sets independently of the active object's material slots."""
import bpy

from . import bake, bundle, manage, targets


def is_slot(source, material):
    return material != source and material.name.startswith("TS.")


def active_source(context):
    obj = context.object
    if obj and obj.type == 'MESH' and obj.active_material_index < len(obj.data.materials):
        return obj.data.materials[obj.active_material_index]


def _selection(context):
    # Baked preview substitutes object slots. Read the original mesh material.
    obj = context.object
    source = active_source(context)
    code = source.ts_set if source else None
    sets = targets.receivers(code) if code else []
    key = (obj.session_uid if obj else None, obj.active_material_index if obj else None,
           obj.select_get() if obj else False, source.session_uid if source else None,
           code.session_uid if code else None, tuple(group.session_uid for group in sets))
    return key, code, sets


def _index_property(field):
    # Material creation and renaming can reorder the list in every window.
    # Store identities, translating to indices only for Blender's template_list.
    def get_index(state):
        uid = state.get(field)
        if uid is None:
            return -1
        return next((i for i, mat in enumerate(bpy.data.materials) if mat.session_uid == uid), -1)

    def set_index(state, index):
        if 0 <= index < len(bpy.data.materials):
            state[field] = bpy.data.materials[index].session_uid
        elif field in state:
            del state[field]

    return bpy.props.IntProperty(get=get_index, set=set_index, options={'SKIP_SAVE'})


class TS_PG_browser(bpy.types.PropertyGroup):
    slot_index: _index_property("slot_uid")
    set_index: _index_property("set_uid")


def browser(context, *, create=False):
    # Window itself cannot own RNA properties. Use one transient entry per window.
    browsers = context.window_manager.ts_browsers
    key = str(context.window.as_pointer())
    state = browsers.get(key)
    if state is None and create:
        state = browsers.add()
        state.name = key
    return state


# Only queue updates on selection changes. Writing RNA during Panel.draw is
# forbidden, and always following on redraw would prevent manual browsing.
_selection_keys = {}
_pending = set()


def follow_selection(context):
    window = context.window.as_pointer()
    key, _, _ = _selection(context)
    if _selection_keys.get(window) == key and browser(context) is not None:
        return
    _selection_keys[window] = key
    _pending.add(window)
    if not bpy.app.timers.is_registered(_sync_pending):
        bpy.app.timers.register(_sync_pending)


def _sync_pending():
    wm = bpy.context.window_manager
    live = {window.as_pointer() for window in wm.windows}
    for closed in _selection_keys.keys() - live:
        del _selection_keys[closed]
    live_keys = {str(ptr) for ptr in live}
    for i in reversed(range(len(wm.ts_browsers))):
        if wm.ts_browsers[i].name not in live_keys:
            wm.ts_browsers.remove(i)
    for window in wm.windows:
        if window.as_pointer() not in _pending:
            continue
        with bpy.context.temp_override(window=window):
            key, code, groups = _selection(bpy.context)
            _selection_keys[window.as_pointer()] = key
            state = browser(bpy.context, create=True)
            state.slot_index = bpy.data.materials.find(code.name) if code else -1
            state.set_index = bpy.data.materials.find(groups[0].name) if groups else -1
        for area in window.screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()
    _pending.clear()


@bpy.app.handlers.persistent
def reset_selection(_):
    if bpy.app.timers.is_registered(_sync_pending):
        bpy.app.timers.unregister(_sync_pending)
    _pending.clear()
    _selection_keys.clear()
    wm = getattr(bpy.context, "window_manager", None)
    if wm is not None:
        wm.ts_browsers.clear()


HELP = {
    'CODES': ("Color Codes", (
        "A color code gives a Blender material a named slot in the GLB.",
        "The swatch helps you spot it. Code uses the name to choose a shader.",
        "Several Blender materials can share a slot.",
    )),
    'SETS': ("Texture Sets", (
        "A texture set groups external images that share one UV layer.",
        "Color codes link Blender materials to sets for baking and preview.",
        "The app chooses which sets each shader reads.",
    )),
    'UV': ("Export UVs", (
        "Bake0 becomes TEXCOORD_0. Bake1 becomes TEXCOORD_1.",
        "These are export channels. Keep your working UV names.",
        "Use a second channel only when the layout differs.",
    )),
}


class TS_OT_help(bpy.types.Operator):
    bl_idname = "texture_sets.help"
    bl_label = "About JOYCO"
    bl_options = {'INTERNAL'}
    topic: bpy.props.EnumProperty(
        items=[(key, title, "") for key, (title, _) in HELP.items()], options={'SKIP_SAVE'})

    @classmethod
    def description(cls, context, properties):
        info = HELP.get(properties.topic)
        return "\n".join(info[1]) if info else cls.bl_label

    def execute(self, context):
        title, lines = HELP[self.topic]

        def draw(menu, context):
            for line in lines:
                menu.layout.label(text=line)

        context.window_manager.popup_menu(draw, title=title, icon='QUESTION')
        return {'FINISHED'}


def help_icon(row, topic):
    row.operator("texture_sets.help", text="", icon='QUESTION', emboss=False).topic = topic


def section(layout, title, topic, action):
    header = layout.row(align=True)
    header.label(text=title)
    help_icon(header, topic)
    header.operator(action, text="New", icon='ADD')


class TS_OT_inspect(bpy.types.Operator):
    bl_idname = "texture_sets.inspect"
    bl_label = "Show in JOYCO"
    bl_description = "Highlight this item in its list without changing assignments"
    material: bpy.props.StringProperty(options={'SKIP_SAVE'})

    def execute(self, context):
        index = bpy.data.materials.find(self.material)
        if index < 0:
            return {'CANCELLED'}
        if self.material.startswith("TS."):
            browser(context, create=True).slot_index = index
        elif self.material.startswith("TX."):
            browser(context, create=True).set_index = index
        else:
            return {'CANCELLED'}
        return {'FINISHED'}


def jump(row, material, text, icon):
    row.alignment = 'LEFT'
    button = row.operator("texture_sets.inspect", text=text, icon=icon, emboss=False)
    button.material = material.name


class MaterialList:
    def filter_items(self, context, data, propname):
        materials = getattr(data, propname)
        flags = self.bitflag_filter_item
        matches = bpy.types.UI_UL_list.filter_items_by_name(self.filter_name, flags, materials, "name")
        hidden = flags if self.use_filter_invert else 0
        return [(matches[i] if matches else flags) if m.name.startswith(self.prefix) else hidden
                for i, m in enumerate(materials)], []


class TS_UL_slots(MaterialList, bpy.types.UIList):
    prefix = "TS."

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        row = layout.row()
        swatch = row.row()
        swatch.ui_units_x = 1.5
        swatch.prop(item, "diffuse_color", text="")
        row.label(text=item.name[3:])
        source = active_source(context)
        if source and source.ts_set == item:
            row.label(text="", icon='CHECKMARK')


class TS_UL_sets(MaterialList, bpy.types.UIList):
    prefix = "TX."

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        row = layout.row()
        source = active_source(context)
        code = source.ts_set if source else None
        linked = code and item in targets.receivers(code)
        row.label(text=item.name[3:], icon='CHECKMARK' if linked else 'TEXTURE')
        row.label(text=item.ts_uv)
        count = row.row()
        count.ui_units_x = 2.5
        count.label(text=str(sum(1 for _ in targets.direct_nodes(item))), icon='IMAGE_DATA')


class TS_OT_new_set(bpy.types.Operator):
    bl_idname = "texture_sets.new_set"
    bl_label = "New Texture Set"
    bl_options = {'UNDO'}
    name: bpy.props.StringProperty(name="Name")
    uv: bpy.props.EnumProperty(name="UV", items=[('Bake0', 'Bake0', ''), ('Bake1', 'Bake1', '')])

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        try:
            mat = manage.create_set(self.name, self.uv)
        except ValueError as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        browser(context, create=True).set_index = bpy.data.materials.find(mat.name)
        return {'FINISHED'}


class TS_OT_new_slot(bpy.types.Operator):
    bl_idname = "texture_sets.new_slot"
    bl_label = "New Color Code"
    bl_options = {'UNDO'}
    name: bpy.props.StringProperty(name="Slot name")
    color: bpy.props.FloatVectorProperty(name="Color", subtype='COLOR', size=4,
                                          default=(.8, .8, .8, 1), min=0, max=1)

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        try:
            mat = manage.create_slot(self.name, self.color)
        except ValueError as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        browser(context, create=True).slot_index = bpy.data.materials.find(mat.name)
        return {'FINISHED'}


class TS_OT_rename(bpy.types.Operator):
    bl_idname = "texture_sets.rename"
    bl_label = "Rename"
    bl_options = {'UNDO'}
    is_slot: bpy.props.BoolProperty(options={'HIDDEN'})
    name: bpy.props.StringProperty(name="New name")

    def invoke(self, context, event):
        mat = selected_slot(context) if self.is_slot else selected_set(context)
        self.name = mat.name[3:]
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        mat = selected_slot(context) if self.is_slot else selected_set(context)
        if not mat:
            return {'CANCELLED'}
        try:
            fn = manage.rename_slot if self.is_slot else manage.rename_set
            fn(mat.name[3:], self.name)
        except ValueError as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        return {'FINISHED'}


class TS_OT_add_map(bpy.types.Operator):
    bl_idname = "texture_sets.add_map"
    bl_label = "Add Map"
    bl_options = {'UNDO'}
    name: bpy.props.StringProperty(name="Map name")
    size: bpy.props.IntProperty(name="Size", default=512, min=1, max=16384)
    srgb: bpy.props.BoolProperty(name="sRGB", default=False)
    floating: bpy.props.BoolProperty(name="Floating point EXR", default=False)

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        group = selected_set(context)
        if not group:
            return {'CANCELLED'}
        try:
            image = manage.add_map(group.name[3:], self.name, self.size,
                                   color_space='sRGB' if self.srgb else 'Non-Color', float_buffer=self.floating)
            image.pack()
        except (ValueError, RuntimeError) as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        return {'FINISHED'}


class TS_OT_assign_slot(bpy.types.Operator):
    bl_idname = "texture_sets.assign_slot"
    bl_label = "Assign Color Code"
    bl_description = "Change the active source material everywhere it is shared"
    bl_options = {'UNDO'}
    clear: bpy.props.BoolProperty(default=False)

    def execute(self, context):
        source = active_source(context)
        mat = selected_slot(context)
        if (not source or not source.is_editable or context.object.get("ts_preview")
                or context.object.material_slots[context.object.active_material_index].link != 'DATA'
                or (not self.clear and (not mat or not is_slot(source, mat)))):
            return {'CANCELLED'}
        source.ts_set = None if self.clear else mat
        return {'FINISHED'}


class TS_OT_receiver(bpy.types.Operator):
    bl_idname = "texture_sets.receiver"
    bl_label = "Edit Bake Receivers"
    bl_description = "Use this set for baking and Blender preview only. Runtime materials live in code"
    bl_options = {'UNDO'}
    remove: bpy.props.BoolProperty(default=False)

    def execute(self, context):
        group, slot = selected_set(context), selected_slot(context)
        if not group or not slot:
            return {'CANCELLED'}
        try:
            fn = manage.remove_receivers if self.remove else manage.add_receivers
            fn(group.name[3:], [slot.name[3:]])
        except ValueError as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        return {'FINISHED'}


class TS_OT_select_slot(bpy.types.Operator):
    bl_idname = "texture_sets.select_slot"
    bl_label = "Select Objects"
    bl_options = {'UNDO'}

    def execute(self, context):
        slot = selected_slot(context)
        if not slot or context.mode != 'OBJECT':
            return {'CANCELLED'}
        for obj in context.view_layer.objects:
            if obj.visible_get():
                match = obj.type == 'MESH' and any(m and m.ts_set == slot for m in obj.data.materials)
                obj.select_set(match)
                if match:
                    context.view_layer.objects.active = obj
        return {'FINISHED'}


def _selected(index, prefix):
    if 0 <= index < len(bpy.data.materials):
        mat = bpy.data.materials[index]
        if mat.name.startswith(prefix):
            return mat


def selected_set(context):
    state = browser(context)
    return _selected(state.set_index, "TX.") if state is not None else None


def selected_slot(context):
    state = browser(context)
    return _selected(state.slot_index, "TS.") if state is not None else None


def draw_slots(layout, context, active):
    section(layout, f"Color Codes ({len(manage.list_slots())})", 'CODES', "texture_sets.new_slot")
    layout.template_list("TS_UL_slots", "", context.blend_data, "materials",
                         browser(context), "slot_index", rows=4)
    slot = selected_slot(context)
    if slot:
        box = layout.box()
        row = box.row()
        row.label(text=slot.name[3:], icon='MATERIAL')
        row.operator("texture_sets.rename", text="", icon='GREASEPENCIL').is_slot = True
        count = sum(1 for obj in context.scene.objects if obj.type == 'MESH'
                    and any(m and m.ts_set == slot for m in obj.data.materials))
        row.operator("texture_sets.select_slot", text=f"Select ({count})")
        if any(targets.direct_nodes(slot)):
            box.label(text="Legacy inline maps", icon='INFO')
            draw_images(box, slot)
            bundle.draw(layout, slot)
            bake.draw(layout, slot)
    obj = context.object
    if obj and obj.type == 'MESH':
        box = layout.box()
        box.label(text=obj.name, icon='OBJECT_DATA')
        if len(obj.material_slots) > 1:
            box.template_list("MATERIAL_UL_matslots", "", obj, "material_slots",
                              obj, "active_material_index", rows=2)
        source = active_source(context)
        if not source:
            box.label(text="Add a source material", icon='INFO')
            return
        links = box.column(align=True)
        links.label(text=source.name, icon='MATERIAL')
        row = links.row(align=True)
        if source.ts_set:
            jump(row.row(), source.ts_set, "Color code: " + source.ts_set.name[3:], 'COLOR')
            names = manage.slot_sets(source.ts_set)
            for name in names:
                group = bpy.data.materials.get("TX." + name)
                if group and group in targets.receivers(source.ts_set):
                    jump(links.row(), group, "Bake set: " + name, 'TEXTURE')
                else:
                    links.label(text="Inline set: " + name, icon='TEXTURE')
            if not names:
                links.label(text="No bake set linked", icon='INFO')
        else:
            row.label(text="No color code assigned", icon='COLOR')
        if active or not source.is_editable or obj.material_slots[obj.active_material_index].link != 'DATA':
            box.label(text="Disable preview to assign" if active else "Use editable data slots", icon='INFO')
            return
        if source.ts_set:
            row.operator("texture_sets.assign_slot", text="", icon='X').clear = True
        if not source.ts_set and not slot:
            box.label(text="Pick a color code above or create one", icon='INFO')
        if slot and slot != source.ts_set and is_slot(source, slot):
            box.operator("texture_sets.assign_slot", text=f"Assign {slot.name[3:]}")


def draw_sets(layout, context, active):
    section(layout, f"Texture Sets ({len(manage.list_sets())})", 'SETS', "texture_sets.new_set")
    layout.template_list("TS_UL_sets", "", context.blend_data, "materials",
                         browser(context), "set_index", rows=3)
    group = selected_set(context)
    if not group:
        return
    box = layout.box()
    sources = manage.sources_by_slot(group.name[3:], context.scene)
    title = box.row(align=True)
    title.label(text=group.name[3:], icon='TEXTURE')
    title.operator("texture_sets.rename", text="", icon='GREASEPENCIL').is_slot = False
    title.operator("texture_sets.add_map", icon='ADD')
    channel = box.row(align=True)
    channel.label(text=group.ts_uv + "  →  TEXCOORD_" + group.ts_uv[-1], icon='UV')
    help_icon(channel, 'UV')
    slot = selected_slot(context)
    if slot and not active:
        linked = group in targets.receivers(slot)
        row = box.row()
        label = "Remove" if linked else "Add"
        row.operator("texture_sets.receiver", text=f"{label} {slot.name[3:]}",
                     icon='REMOVE' if linked else 'ADD').remove = linked
    scripts = {node.image.ts_bake_script.name for node in targets.direct_nodes(group)
               if node.image.ts_pass == 'CUSTOM' and node.image.ts_bake_script}
    for script in sorted(scripts):
        box.label(text=script, icon='TEXT')
    draw_images(box, group)
    count = sum(len(names) for names in sources.values())
    header, body = layout.panel("texture_sets.blender_materials", default_closed=False)
    header.label(text=f"Blender Materials ({count})", icon='MATERIAL')
    if body:
        if not sources:
            body.label(text="No bake receivers", icon='INFO')
        for code, names in sources.items():
            col = body.column(align=True)
            jump(col.row(), bpy.data.materials["TS." + code], "Color code: " + code, 'COLOR')
            for name in names:
                line = col.row(align=True)
                line.separator(factor=1.5)
                line.label(text=name, icon='MATERIAL')
            if not names:
                col.label(text="No sources in this scene", icon='INFO')
    bundle.draw(layout, group)
    bake.draw(layout, group)


# Blender fills ID previews asynchronously. The sidebar can otherwise stay on
# the loading icon until the next mouse movement.
_preview_key = None
_redraws = 0


def _refresh_previews():
    global _redraws
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == 'VIEW_3D':
                for region in area.regions:
                    if region.type == 'UI':
                        region.tag_redraw()
    _redraws -= 1
    return 0.25 if _redraws > 0 else None


def draw_images(layout, material):
    global _preview_key, _redraws
    images = list(targets.nodes(material))
    if not images:
        layout.label(text="No images assigned", icon='IMAGE_DATA')
        return
    key = tuple(node.image.session_uid for node in images)
    if _preview_key != key:
        _preview_key = key
        _redraws = 12
        if not bpy.app.timers.is_registered(_refresh_previews):
            bpy.app.timers.register(_refresh_previews, first_interval=0.15)
    grid = layout.grid_flow(row_major=True, columns=2, even_columns=True, align=False)
    for node in images:
        image = node.image
        cell = grid.column(align=True)
        preview = cell.row()
        preview.alignment = 'CENTER'
        preview.template_icon(icon_value=image.preview_ensure().icon_id, scale=4.5)
        button = cell.operator("texture_sets.open_image", text=node.ts_map_name or image.name,
                               icon='ZOOM_IN')
        button.image_id = str(image.session_uid)


class TS_OT_open_image(bpy.types.Operator):
    bl_idname = "texture_sets.open_image"
    bl_label = "Open in Image Editor"
    image_id: bpy.props.StringProperty(options={'SKIP_SAVE'})

    _window = None

    @classmethod
    def description(cls, context, properties):
        image = cls.find_image(properties.image_id)
        if not image:
            return cls.bl_label
        script = image.ts_bake_script if image.ts_pass == 'CUSTOM' else None
        origin = script.name if script else image.bl_rna.properties["ts_pass"].enum_items[image.ts_pass].name
        return f"Open {image.name} in the Image Editor\nBake preset: {origin}"

    @staticmethod
    def find_image(image_id):
        return next((i for i in bpy.data.images if str(i.session_uid) == image_id), None)

    def execute(self, context):
        image = self.find_image(self.image_id)
        if not image:
            self.report({'WARNING'}, "Image no longer exists")
            return {'CANCELLED'}
        windows = context.window_manager.windows
        window = next((w for w in windows if w.as_pointer() == self._window
                       and len(w.screen.areas) == 1 and w.screen.areas[0].type == 'IMAGE_EDITOR'), None)
        if not window:
            before = set(windows)
            bpy.ops.wm.window_new()
            window = next((w for w in windows if w not in before), None)
            if not window:
                self.report({'ERROR'}, "Could not open an Image Editor window")
                return {'CANCELLED'}
            type(self)._window = window.as_pointer()
        area = window.screen.areas[0]
        area.type = 'IMAGE_EDITOR'
        area.spaces.active.image = image
        region = next(r for r in area.regions if r.type == 'WINDOW')
        with context.temp_override(window=window, area=area, region=region):
            bpy.ops.image.view_all(fit_view=True)
        return {'FINISHED'}
