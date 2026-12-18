"""Browse all texture sets independently of the active object's material slots."""
import bpy

from . import bake, bundle, manage, targets


def is_slot(source, material):
    return material != source and material.name.startswith("TS.")


def active_source(context):
    obj = context.object
    if obj and obj.type == 'MESH' and obj.active_material_index < len(obj.data.materials):
        return obj.data.materials[obj.active_material_index]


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
        row.label(text=item.name[3:], icon='TEXTURE')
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
        context.window_manager.ts_set_index = bpy.data.materials.find(mat.name)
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
            group = selected_set(context)
            mat = manage.create_slot(self.name, self.color)
        except ValueError as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        if group:
            context.window_manager.ts_set_index = bpy.data.materials.find(group.name)
        context.window_manager.ts_slot_index = bpy.data.materials.find(mat.name)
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
        key = "ts_slot_index" if self.is_slot else "ts_set_index"
        setattr(context.window_manager, key, bpy.data.materials.find(mat.name))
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
    return _selected(context.window_manager.ts_set_index, "TX.")


def selected_slot(context):
    return _selected(context.window_manager.ts_slot_index, "TS.")


def draw_slots(layout, context, active):
    header = layout.row(align=True)
    header.label(text=f"Color Codes ({len(manage.list_slots())})")
    header.operator("texture_sets.new_slot", text="New", icon='ADD')
    layout.template_list("TS_UL_slots", "", context.blend_data, "materials",
                         context.window_manager, "ts_slot_index", rows=4)
    slot = selected_slot(context)
    if slot:
        box = layout.box()
        row = box.row()
        row.label(text=slot.name[3:], icon='MATERIAL')
        row.operator("texture_sets.rename", text="", icon='GREASEPENCIL').is_slot = True
        count = sum(1 for obj in context.scene.objects if obj.type == 'MESH'
                    and any(m and m.ts_set == slot for m in obj.data.materials))
        row.operator("texture_sets.select_slot", text=f"Select ({count})")
        header, body = layout.panel("texture_sets.slot_details", default_closed=True)
        header.label(text="Flat material")
        if body:
            body.prop(slot, "metallic")
            body.prop(slot, "roughness")
            body.prop(slot, "ts_u16")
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
        row = box.row(align=True)
        row.label(text=source.name)
        row.label(text=source.ts_set.name[3:] if source.ts_set else "Unassigned", icon='FORWARD')
        if active or not source.is_editable or obj.material_slots[obj.active_material_index].link != 'DATA':
            box.label(text="Disable preview to assign" if active else "Use editable data slots", icon='INFO')
            return
        if source.ts_set:
            row.operator("texture_sets.assign_slot", text="", icon='X').clear = True
        if slot and slot != source.ts_set and is_slot(source, slot):
            box.operator("texture_sets.assign_slot", text=f"Assign {slot.name[3:]}")


def draw_sets(layout, context, active):
    header = layout.row(align=True)
    header.label(text=f"Texture Sets ({len(manage.list_sets())})")
    header.operator("texture_sets.new_set", text="New", icon='ADD')
    layout.template_list("TS_UL_sets", "", context.blend_data, "materials",
                         context.window_manager, "ts_set_index", rows=3)
    group = selected_set(context)
    if not group:
        return
    box = layout.box()
    codes = [m.name[3:] for m in bpy.data.materials if m.name.startswith("TS.") and group in targets.receivers(m)]
    title = box.row(align=True)
    title.label(text=group.name[3:], icon='TEXTURE')
    title.operator("texture_sets.rename", text="", icon='GREASEPENCIL').is_slot = False
    title.operator("texture_sets.add_map", icon='ADD')
    box.label(text="Bake receivers: " + (", ".join(codes) or "None"))
    slot = selected_slot(context)
    if slot and not active:
        linked = group in targets.receivers(slot)
        row = box.row()
        label = "Remove" if linked else "Add"
        row.operator("texture_sets.receiver", text=f"{label} {slot.name[3:]}",
                     icon='REMOVE' if linked else 'ADD').remove = linked
    draw_images(box, group)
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
        return f"Open {image.name} in the Image Editor" if image else cls.bl_label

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
