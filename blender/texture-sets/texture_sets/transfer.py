"""Resample whole, already-baked texture tiles onto an axis-aligned atlas."""
import bpy
import numpy as np


def resize_axis(pixels, length):
    # Separable Lanczos-3. Round after each axis, in encoded image space.
    size = len(pixels)
    if size == length:
        return pixels
    scale = max(1, size / length)
    centers = (np.arange(length) + 0.5) * (size / length)
    result = np.empty((length, *pixels.shape[1:]), dtype=np.uint8)
    for i, center in enumerate(centers):
        start = max(0, int(center - 3 * scale + 0.5))
        stop = min(size, int(center + 3 * scale + 0.5))
        x = (np.arange(start, stop) + 0.5 - center) / scale
        weights = np.sinc(x) * np.sinc(x / 3)
        weights = np.rint(weights * (2**22 / weights.sum())).astype(np.int32)
        values = np.einsum('i,ijk->jk', weights, pixels[start:stop], dtype=np.int32)
        result[i] = np.clip((values + 2**21) >> 22, 0, 255)
    return result


def texture(socket):
    if not socket.links:
        raise ValueError(f"Connect an image to {socket.name}")
    link = socket.links[0]
    node = link.from_node
    channel = None
    if node.type == 'SEPARATE_COLOR' and node.mode == 'RGB':
        channel = list(node.outputs).index(link.from_socket)
        if not node.inputs[0].is_linked:
            raise ValueError(f"{node.name}: missing source image")
        link = node.inputs[0].links[0]
        node = link.from_node
    if node.type != 'TEX_IMAGE' or not node.image or link.from_socket.name != 'Color':
        raise ValueError(f"{socket.name}: transfer requires an Image Texture")
    vector = node.inputs['Vector']
    while vector.is_linked:
        link = vector.links[0]
        parent = link.from_node
        if parent.type == 'UVMAP':
            return node.image, parent.uv_map, channel
        if parent.type == 'TEX_COORD' and link.from_socket.name == 'UV':
            break
        if parent.type == 'MAPPING' and parent.inputs[0].is_linked and all(
            not inp.is_linked and tuple(inp.default_value) == (value,) * 3
            for inp, value in zip(list(parent.inputs)[1:], (0, 0, 1))
        ):
            vector = parent.inputs[0]
        elif parent.type == 'REROUTE':
            vector = parent.inputs[0]
        else:
            raise ValueError(f"{node.name}: transfer requires plain source UVs")
    return node.image, '', channel


def inputs(mat, kind):
    out = mat.node_tree.get_output_node('CYCLES') if mat.node_tree else None
    links = out.inputs['Surface'].links if out else ()
    if not links or links[0].from_node.type != 'BSDF_PRINCIPLED':
        raise ValueError(f"{mat.name}: transfer requires a Principled BSDF")
    sockets = links[0].from_node.inputs
    if kind == 'TRANSFER_MR':
        return [texture(sockets['Roughness']), texture(sockets['Metallic'])]
    if kind == 'TRANSFER_NORMAL':
        links = sockets['Normal'].links
        if not links or links[0].from_node.type != 'NORMAL_MAP' or links[0].from_node.space != 'TANGENT':
            raise ValueError(f"{mat.name}: connect a tangent-space Normal Map")
        return [texture(links[0].from_node.inputs['Color'])]
    return [texture(sockets['Base Color'])]


def coords(layer, mask):
    data = np.empty((len(mask), 2), np.float32)
    layer.uv.foreach_get('vector', data.ravel())
    return data[mask].astype(np.float64)


def tiles(receivers, targets, uv, size, kind):
    plans = {}
    for obj in receivers:
        mesh = obj.data
        counts = np.empty(len(mesh.polygons), np.int32)
        slots = np.empty_like(counts)
        mesh.polygons.foreach_get('loop_total', counts)
        mesh.polygons.foreach_get('material_index', slots)
        slots = np.repeat(slots, counts)
        for i, mat in enumerate(mesh.materials):
            if not mat or mat.ts_set not in targets or not np.any(slots == i):
                continue
            maps = inputs(mat, kind)
            active = next((layer for layer in mesh.uv_layers if layer.active_render), None)
            layers = {mesh.uv_layers.get(key) if key else active for _, key, _ in maps}
            if None in layers or len(layers) != 1:
                raise ValueError(f"{obj.name}: expected one source UV layer")
            src = coords(layers.pop(), slots == i)
            dst = coords(mesh.uv_layers[uv], slots == i) * size
            if src.min() < -1e-5 or src.max() > 1.00001:
                raise ValueError(f"{obj.name}: transfer does not support repeating source UVs")
            # Fit each axis independently and verify every corner against integer pixel bounds.
            spread = np.ptp(src, axis=0)
            if np.any(spread < 1e-6):
                raise ValueError(f"{obj.name}: degenerate UVs")
            extent = np.rint(np.ptp(dst, axis=0) / spread).astype(int)
            origin = np.rint((dst - src * extent).mean(axis=0)).astype(int)
            if np.any(extent <= 0) or not np.allclose(dst, src * extent + origin, rtol=0, atol=.025):
                raise ValueError(f"{obj.name}: UVs must describe an unrotated, pixel-aligned tile")
            key = (*origin, *extent)
            if plans.setdefault(key, maps) != maps:
                raise ValueError(f"{obj.name}: different source textures occupy the same tile")
    if not plans:
        raise ValueError("No faces mapped to the atlas")
    return plans


def pixels(image):
    if image.source != 'FILE' or not all(image.size) or (image.is_float and image.file_format != 'PNG'):
        raise ValueError(f"{image.name}: expected a byte image or 16-bit PNG")
    image.colorspace_settings.name = 'Non-Color'
    data = np.empty((image.size[1], image.size[0], 4), np.float32)
    image.pixels.foreach_get(data.ravel())
    if not np.all(data[:, :, 3] == 1):
        raise ValueError(f"{image.name}: RGB transfer does not support cutouts")
    rgb = data[::-1, :, :3]
    if image.is_float:
        # The RGB8 atlas uses the high byte of each 16-bit PNG sample.
        return (np.rint(rgb * 65535).astype(np.uint16) >> 8).astype(np.uint8)
    return np.rint(rgb * 255).astype(np.uint8)


def channel_pixels(image, channel):
    rgb = pixels(image)
    if channel is not None:
        return rgb[:, :, channel]
    if not np.array_equal(rgb[:, :, 0], rgb[:, :, 1]) or not np.array_equal(rgb[:, :, 0], rgb[:, :, 2]):
        raise ValueError(f"{image.name}: use Separate Color to select a scalar channel")
    return rgb[:, :, 0]


def resize_tile(data, width, height):
    data = resize_axis(data.swapaxes(0, 1), width).swapaxes(0, 1)
    return resize_axis(data, height)


def transfer(image, receivers, targets, uv, margin, output):
    if image.is_float:
        raise ValueError("Transfer requires a byte atlas")
    width, height = image.size
    atlas = np.zeros((height, width, 4), np.uint8)
    for (x, y, w, h), maps in tiles(receivers, targets, uv, (width, height), image.ts_pass).items():
        top = height - y - h
        if min(x, top, width - x - w, height - top - h) < margin:
            raise ValueError("Tile padding exceeds the atlas boundary. Check bake margin")
        tile = atlas[top-margin:top+h+margin, x-margin:x+w+margin]
        if tile[:, :, 3].any():
            raise ValueError("Overlapping atlas tiles. Check UVs and bake margin")
        if image.ts_pass == 'TRANSFER_MR':
            data = np.full((h, w, 3), 255, np.uint8)
            for index, (src, _, channel) in enumerate(maps, 1):
                scalar = channel_pixels(src, channel)[:, :, None]
                data[:, :, index] = resize_tile(scalar, w, h)[:, :, 0]
        else:
            data = resize_tile(pixels(maps[0][0]), w, h)
        if image.ts_pass == 'TRANSFER_NORMAL':
            vectors = data.astype(np.float32) - 127.5
            vectors /= np.linalg.norm(vectors, axis=2, keepdims=True)
            data = np.rint(127.5 * (vectors + 1)).astype(np.uint8)
        tile[:, :, :3] = np.pad(data, ((margin, margin), (margin, margin), (0, 0)), mode='edge')
        tile[:, :, 3] = 255
    atlas[:, :, 3] = 255
    result = bpy.data.images.new("Transferred atlas", width, height, alpha=False)
    result.colorspace_settings.name = 'Non-Color'
    result.pixels.foreach_set((atlas[::-1].astype(np.float32) / 255).ravel())
    result.filepath_raw = output
    result.file_format = 'PNG'
    result.save()
