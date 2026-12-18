"""Image-to-image atlas recipes. All coordinates use a top-left origin."""
import bpy
import numpy as np


def read(image):
    image.alpha_mode = 'CHANNEL_PACKED'
    image.colorspace_settings.name = 'Non-Color'
    if not all(image.size):
        raise ValueError(f"Cannot read {image.name}")
    pixels = np.empty((image.size[1], image.size[0], 4), 'f4')
    image.pixels.foreach_get(pixels.ravel())
    return pixels[::-1]


def log_light(rgb, stops):
    if not np.isfinite(stops) or stops <= 0:
        raise ValueError("Light range must be positive")
    encoded = np.log2(1 + 128 * np.maximum(rgb, 0)) / stops
    if not np.isfinite(encoded).all() or encoded.max() > 1:
        raise ValueError("Light exceeds the selected log range")
    return encoded


def patches(recipe, width, height):
    if __package__:
        from .transfer import resize_axis
    else:
        from transfer import resize_axis

    pixels = read(recipe['source'])
    if 'stops' in recipe:
        pixels = log_light(pixels[:, :, :3], recipe['stops'])
    data = np.rint(pixels * 255).clip(0, 255).astype('u1')
    pad = recipe.get('padding', 0)
    if 'background' in recipe:
        bg = read(recipe['background'])
        out = np.pad(np.rint(bg[:, :, :data.shape[2]] * 255).clip(0, 255).astype('u1'),
                     ((0, height - len(bg)), (0, width - bg.shape[1]), (0, 0)), mode='edge')
    else:
        out = np.zeros((height, width, data.shape[2]), 'u1')
    occupied = np.zeros((height, width), bool)
    regions = np.asarray(recipe['regions'])
    if not regions.size or regions.dtype.kind not in 'iu':
        raise ValueError("Specify at least one integer source and destination rectangle")
    for u, v, w, h, x, y, tw, th in regions.reshape(-1, 8):
        if w > data.shape[1] * 2 or h > data.shape[0] * 2:
            raise ValueError("Source rectangle exceeds the image and its edge gutters")
        if min(w, h, tw, th) <= 0 or min(pad, x-pad, y-pad, width-x-tw-pad, height-y-th-pad) < 0:
            raise ValueError("Invalid atlas region or padding")
        dest = np.s_[y-pad:y+th+pad, x-pad:x+tw+pad]
        if occupied[dest].any():
            raise ValueError("Overlapping atlas regions")
        occupied[dest] = True
        crop = data[np.clip(np.arange(v, v+h), 0, len(data)-1)[:, None],
                    np.clip(np.arange(u, u+w), 0, data.shape[1]-1)]
        if (w, h) != (tw, th):
            crop = resize_axis(crop.swapaxes(0, 1), tw).swapaxes(0, 1)
            crop = resize_axis(crop, th)
        out[dest] = np.pad(crop, ((pad, pad), (pad, pad), (0, 0)), mode='edge') if pad else crop
    return out


def sample(data, coords):
    xy = np.clip(coords * np.array(data.shape[1::-1], 'f4') - .5, 0, np.array(data.shape[1::-1]) - 1)
    x, y = xy.astype(int).T
    u, v = np.minimum(x+1, data.shape[1]-1), np.minimum(y+1, len(data)-1)
    a, b = (xy - np.stack((x, y), axis=1)).T[:, :, None]
    return ((data[y, x] * (1-a) + data[y, u] * a) * (1-b) +
            (data[v, x] * (1-a) + data[v, u] * a) * b).astype(data.dtype)


def dilate(out, mask, radius):
    """Nearest covered texel within a disk, breaking ties by column then row."""
    if not 0 <= radius <= max(mask.shape):
        raise ValueError("Invalid margin")
    if not radius:
        return
    rows = np.arange(len(mask), dtype='i4')[:, None]
    above = np.maximum.accumulate(np.where(mask, rows, -len(mask)-1), axis=0)
    below = np.minimum.accumulate(np.where(mask, rows, len(mask)*2)[::-1], axis=0)[::-1]
    closest = np.where(rows-above <= below-rows, above, below)
    y, x = np.where(~mask)
    best = np.full(len(y), radius**2 + 1, 'i4')
    for dx in range(-radius, radius+1):
        u = (x + dx).clip(0, mask.shape[1]-1)
        v = closest[y, u]
        distance = (v-y)**2 + dx**2
        take = distance < best
        best[take] = distance[take]
        out[y[take], x[take]] = out[v[take], u[take]]


def triangles(receivers, targets, uv, recipe):
    for obj in receivers:
        mesh = obj.data
        slots = [i for i, mat in enumerate(mesh.materials) if mat and mat.ts_set in targets]
        ids = np.empty(len(mesh.loop_triangles), 'i4')
        mesh.loop_triangles.foreach_get('material_index', ids)
        loops = np.empty((len(ids), 3), 'i4')
        mesh.loop_triangles.foreach_get('loops', loops.ravel())
        loops = loops[np.isin(ids, slots)]
        if not loops.size:
            continue
        dst = np.empty((len(mesh.loops), 2), 'f4')
        mesh.uv_layers[uv].uv.foreach_get('vector', dst.ravel())
        dst[:, 1] = 1 - dst[:, 1]
        fields = []
        for key in ('light_uv', 'color_uv'):
            if key not in recipe:
                continue
            layer = mesh.uv_layers.get(recipe[key])
            if layer:
                coords = np.empty_like(dst)
                layer.uv.foreach_get('vector', coords.ravel())
                coords[:, 1] = 1 - coords[:, 1]
                fields.append(coords)
                continue
            attr = mesh.attributes.get(recipe[key])
            if not attr or attr.domain != 'CORNER' or attr.data_type != 'FLOAT_VECTOR':
                raise ValueError(f"{obj.name}: missing UV or corner vectors for {key}")
            values = np.empty((len(mesh.loops), 3), 'f4')
            attr.data.foreach_get('vector', values.ravel())
            if key == 'light_uv':
                # Optional V residual from converting imported coordinates to Blender UVs.
                dst[:, 1] += values[:, 2]
            fields.append(values[:, :2])
        yield np.column_stack([dst, *fields])[loops]


def raster(positions, width, height):
    """Rasterize into triangle ids and barycentric weights at texel centers."""
    index = np.full((height, width), -1, 'i4')
    weights = np.empty((height, width, 3), 'f4')
    pixels = (positions * np.array([width, height], 'f4') - .5).astype('f8')
    lower = np.maximum(np.ceil(pixels.min(1)).astype(int), 0)
    upper = np.minimum(np.floor(pixels.max(1)).astype(int), [width-1, height-1])
    for i in np.flatnonzero((lower <= upper).all(1)):
        (x, y), (u, v), (w, z) = pixels[i]
        det = (u-x)*(z-y) - (v-y)*(w-x)
        if abs(det) < 1e-9:
            continue
        x0, y0 = lower[i]
        x1, y1 = upper[i] + 1
        dx = np.arange(x0, x1) - x
        dy = np.arange(y0, y1)[:, None] - y
        a = (dx*(z-y) - dy*(w-x)) / det
        b = (dy*(u-x) - dx*(v-y)) / det
        inside = (a >= 0) & (b >= 0) & (a+b <= 1)
        index[y0:y1, x0:x1][inside] = i
        weights[y0:y1, x0:x1][inside] = np.stack((1-a-b, a, b), axis=2)[inside]
    return index, weights


def reproject(recipe, width, height, receivers, targets, uv):
    if not recipe.get('light_uv'):
        raise ValueError("Set the light source UV name")
    light = read(recipe['source'])[:, :, :3]
    color = None
    if 'color_uv' in recipe:
        if not recipe.get('color') or not recipe.get('gain', 0) > 0:
            raise ValueError("Set a color image and a positive decode gain")
        color = np.rint(read(recipe['color']) * 255).astype('f8') / 255
    chunks = list(triangles(receivers, targets, uv, recipe))
    if not chunks:
        raise ValueError("No atlas faces on the source meshes")
    faces = np.concatenate(chunks)
    if not np.isfinite(faces).all():
        raise ValueError("UV coordinates must be finite")
    index, weights = raster(faces[:, :, :2], width, height)
    mask = index >= 0
    if not mask.any():
        raise ValueError("Bake UVs cover no texels")
    out = np.zeros((height, width, 4 if color is not None else 3), 'f4')
    for y in range(0, height, 64):
        rows = slice(y, y+64)
        valid = mask[rows]
        if not valid.any():
            continue
        src = faces[index[rows][valid], :, 2:]
        coords = (src * weights[rows][valid][:, :, None]).sum(1)
        rgb = sample(light, coords[:, :2])
        if color is None:
            out[rows][valid] = log_light(rgb, recipe['stops'])
        else:
            rgba = sample(color, coords[:, 2:])
            c = rgba[:, :3]
            linear = np.where(c <= .04045, c / 12.92, ((c + .055) / 1.055)**2.4)
            val = linear * rgb / recipe['gain']
            rgba[:, :3] = np.where(val <= .0031308, 12.92 * val, 1.055 * np.maximum(val, 0)**(1/2.4) - .055)
            out[rows][valid] = rgba
    dilate(out, mask, recipe['padding'])
    return np.rint(out.clip(0, 1) * 255).astype('u1')


def build(image, receivers, targets, uv, output):
    recipe = image.get('ts_atlas')
    if not recipe or not recipe.get('source'):
        raise ValueError("Configure the atlas source first")
    if image.is_float:
        raise ValueError("Use a byte PNG target for an atlas recipe")
    w, h = image.size
    if 'regions' in recipe:
        data = patches(recipe, w, h)
    else:
        data = reproject(recipe, w, h, receivers, targets, uv)
    rgba = np.ones((h, w, 4), 'f4')
    rgba[:, :, :data.shape[2]] = data[::-1] / 255
    result = bpy.data.images.new("Atlas", w, h, alpha=bool(recipe.get("alpha", False)))
    result.alpha_mode = 'CHANNEL_PACKED'
    result.colorspace_settings.name = 'Non-Color'
    result.pixels.foreach_set(rgba.ravel())
    result.file_format = 'PNG'
    result.filepath_raw = output
    result.save()
