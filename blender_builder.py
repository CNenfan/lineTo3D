#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Blender 后台脚本：把提取好的线条采样点建成 .blend 文件。

一般情况下不需要手动运行，lineart_to_blender.py 会自动调用本脚本。
如果想手动运行，可以这样：
  blender --background --python blender_builder.py -- \
      --data 中间数据.npz --output 结果.blend

参数说明：
  --data             中间数据文件（.npz，由 lineart_to_blender.py 生成）
  --output           输出 .blend 文件路径
  --world-size       模型大小（米）
  --point-size       点（小球）半径
  --line-thickness   黑色线条粗细
  --line-color       线条颜色（十六进制，如 000000）
  --point-color      点的颜色（十六进制，如 FF8800）
  --background-color 场景背景颜色（十六进制）
  --image            可选：原线稿图片路径，会在模型后面放一块显示它的平面
  --with-camera      可选：在场景里生成一台朝向模型的摄像机（默认不生成）
  --with-light       可选：在场景里生成一盏太阳光（默认不生成）
"""
import argparse
import math
import sys

import numpy as np
import bpy
import bmesh
from mathutils import Vector


def parse_hex(color: str):
    """把 '#RRGGBB' 或 'RRGGBB' 转成 0~1 的 RGB。"""
    color = color.lstrip("#")
    if len(color) == 3:
        color = "".join(ch * 2 for ch in color)
    return tuple(int(color[i:i + 2], 16) / 255.0 for i in (0, 2, 4))


def make_material(name: str, color, emission: float = 0.0):
    """创建带颜色的材质。"""
    mat = bpy.data.materials.new(name)
    if mat.node_tree is None:
        mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf is not None:
        bsdf.inputs["Base Color"].default_value = (*color, 1.0)
        bsdf.inputs["Roughness"].default_value = 0.4
        if emission:
            bsdf.inputs["Emission Color"].default_value = (*color, 1.0)
            bsdf.inputs["Emission Strength"].default_value = emission
    return mat


def clear_scene():
    """清空当前场景，避免默认物体干扰。"""
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)


def add_camera(world_size: float):
    """在斜上方放一台朝向模型中心的相机。"""
    cam_data = bpy.data.cameras.new("Camera")
    cam = bpy.data.objects.new("Camera", cam_data)
    bpy.context.collection.objects.link(cam)
    bpy.context.scene.camera = cam
    distance = world_size * 1.2
    cam.location = Vector((distance * 0.55, -distance * 0.65, distance * 0.75))
    direction = Vector((0.0, 0.0, 0.0)) - cam.location
    cam.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    return cam


def add_sun():
    """加一盏太阳光。"""
    sun_data = bpy.data.lights.new("Sun", type="SUN")
    sun_data.energy = 3.0
    sun = bpy.data.objects.new("Sun", sun_data)
    bpy.context.collection.objects.link(sun)
    sun.rotation_euler = (math.radians(50), 0.0, math.radians(30))
    return sun


def add_image_plane(image_path: str, world_size: float):
    """在模型后面放一块显示原线稿的平面。"""
    image = bpy.data.images.load(image_path)
    width, height = image.size
    if width <= 0 or height <= 0:
        return None
    scale = world_size / max(width, height)
    bpy.ops.mesh.primitive_plane_add(
        size=1.0, location=(0.0, 0.0, -world_size * 0.01)
    )
    plane = bpy.context.object
    plane.name = "ReferenceImage"
    plane.scale = (width * scale, height * scale, 1.0)
    mat = bpy.data.materials.new("ReferenceImageMat")
    if mat.node_tree is None:
        mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    texture_node = mat.node_tree.nodes.new("ShaderNodeTexImage")
    texture_node.image = image
    if bsdf is not None:
        mat.node_tree.links.new(texture_node.outputs["Color"], bsdf.inputs["Base Color"])
    if plane.data.materials:
        plane.data.materials[0] = mat
    else:
        plane.data.materials.append(mat)
    return plane

def _dissolve_degenerate_faces(mesh_obj):
    """把填充网格里零面积的退化面（细长三角条）溶解掉，便于 3D 打印。

    Blender 的 2D 填充在浅阶梯、近似共线的轮廓处会生成很多零面积细长
    三角形，3D 打印切片时会报错。这里逐个溶解这些退化面"中间"的顶点，
    把细条直接抹平。
    """
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.remove_doubles(threshold=1e-7)
    bm = bmesh.from_edit_mesh(mesh_obj.data)

    dissolved = 0
    max_rounds = 100000
    while dissolved < max_rounds:
        degenerate = [f for f in bm.faces if abs(f.calc_area()) < 1e-9]
        if not degenerate:
            break
        verts = list(degenerate[0].verts)
        middle = None
        best_angle = -1.0
        for i, v in enumerate(verts):
            prev = verts[i - 1]
            nxt = verts[(i + 1) % len(verts)]
            vec_a = (prev.co - v.co).normalized()
            vec_b = (nxt.co - v.co).normalized()
            angle = math.degrees(vec_a.angle(vec_b))
            if angle > best_angle:
                best_angle = angle
                middle = v
        if middle is None or best_angle < 170.0:
            print("警告：存在无法自动修复的退化面，已跳过。")
            break
        bmesh.ops.dissolve_verts(bm, verts=[middle])
        dissolved += 1

    bmesh.update_edit_mesh(mesh_obj.data)
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.dissolve_degenerate(threshold=1e-7)
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.remove_doubles(threshold=1e-7)
    bpy.ops.object.mode_set(mode="OBJECT")
    print("已清理退化面：溶解 %d 个顶点" % dissolved)
    return dissolved


def _split_nonmanifold_edges(mesh_obj):
    """把加厚后残留的非流形边拆开（例如内孔收缩到单点形成的竖直接缝）。

    Solidify 之后如果原平面有"捏合点"（孔边界自接触），会生成 4 个以上
    侧壁共用的竖直边，属于非流形边。拆开后每个侧壁各用一条边，整体就是
    规范的流形网格，可以直接用于 3D 打印。
    """
    bpy.ops.object.mode_set(mode="EDIT")
    bm = bmesh.from_edit_mesh(mesh_obj.data)
    bad_edges = [
        e for e in bm.edges
        if not e.is_manifold and not e.is_boundary and not e.is_wire
    ]
    if bad_edges:
        bmesh.ops.split_edges(bm, edges=bad_edges)
        bmesh.update_edit_mesh(mesh_obj.data)
    bpy.ops.object.mode_set(mode="OBJECT")
    print("已拆开非流形边：%d 条" % len(bad_edges))
    return len(bad_edges)


def build_solid_shape(loops, scale, cx, cy, line_color, thickness):
    """把轮廓曲线在 Blender 里填充成实体平面，并加上厚度。"""
    curve = bpy.data.curves.new("SolidShapeCurve", "CURVE")
    curve.dimensions = "2D"
    curve.fill_mode = "BOTH"
    curve.resolution_u = 1
    for loop in loops:
        world_points = [
            ((float(p[1]) - cx) * scale, (cy - float(p[0])) * scale)
            for p in loop
        ]
        spline = curve.splines.new("POLY")
        spline.use_cyclic_u = True
        spline.points.add(len(world_points) - 1)
        for k, (x, y) in enumerate(world_points):
            spline.points[k].co = (x, y, 0.0, 1.0)

    curve_obj = bpy.data.objects.new("SolidShape", curve)
    bpy.context.collection.objects.link(curve_obj)
    bpy.ops.object.select_all(action="DESELECT")
    curve_obj.select_set(True)
    bpy.context.view_layer.objects.active = curve_obj
    bpy.ops.object.convert(target="MESH")

    mesh_obj = bpy.context.object
    mesh_obj.name = "SolidShape"
    # 先把零面积退化面清掉，保证网格符合 3D 打印规范
    _dissolve_degenerate_faces(mesh_obj)

    if thickness > 0:
        solidify = mesh_obj.modifiers.new(name="Solidify", type="SOLIDIFY")
        solidify.thickness = thickness
        solidify.offset = 0.0
        solidify.use_even_offset = True
        # 应用加厚，再拆开残留的非流形边，输出可直接打印的流形网格
        bpy.ops.object.modifier_apply(modifier="Solidify")
        _split_nonmanifold_edges(mesh_obj)

    material = make_material("ShapeMat", parse_hex(line_color))
    if mesh_obj.data.materials:
        mesh_obj.data.materials[0] = material
    else:
        mesh_obj.data.materials.append(material)
    return mesh_obj


def main():
    argv = sys.argv
    if "--" in argv:
        argv = argv[argv.index("--") + 1:]
    else:
        argv = []
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--world-size", type=float, default=2.0)
    parser.add_argument("--point-size", type=float, default=0.006)
    parser.add_argument("--line-thickness", type=float, default=0.0015)
    parser.add_argument("--line-color", default="000000")
    parser.add_argument("--point-color", default="FF8800")
    parser.add_argument("--background-color", default="1A1A1A")
    parser.add_argument("--mode", default="solid")
    parser.add_argument("--thickness", type=float, default=0.02)
    parser.add_argument("--image", default=None)
    parser.add_argument("--with-camera", action="store_true", help="生成摄像机（默认不生成）")
    parser.add_argument("--with-light", action="store_true", help="生成灯光（默认不生成）")
    args = parser.parse_args(argv)

    data = np.load(args.data, allow_pickle=True)
    mode = args.mode
    if "mode" in data.files:
        mode = str(data["mode"])
    width = int(data["width"])
    height = int(data["height"])
    if width <= 0 or height <= 0:
        raise SystemExit("数据中没有图片尺寸信息。")

    clear_scene()

    scale = args.world_size / max(width, height)
    cx, cy = width / 2.0, height / 2.0

    if mode == "solid":
        loops = data["loops"]
        if len(loops) == 0:
            raise SystemExit("没有可用的轮廓数据，无法生成文件。")
        main_obj = build_solid_shape(loops, scale, cx, cy, args.line_color, args.thickness)
    else:
        points = data["points"]
        edges = data["edges"]
        if len(points) == 0:
            raise SystemExit("没有可用的线条采样点，无法生成文件。")

        vertices = []
        for py, px in points:
            vertices.append(((float(px) - cx) * scale, (cy - float(py)) * scale, 0.0))
        edge_list = [(int(a), int(b)) for a, b in edges]

        mesh = bpy.data.meshes.new("LineArtMesh")
        mesh.from_pydata(vertices, edge_list, [])
        mesh.update()
        line_obj = bpy.data.objects.new("LineArt", mesh)
        bpy.context.collection.objects.link(line_obj)
        line_obj.select_set(True)
        bpy.context.view_layer.objects.active = line_obj

        line_material = make_material("LineMat", parse_hex(args.line_color))
        mesh.materials.append(line_material)

        line_obj.modifiers.new(name="Skin", type="SKIN")
        try:
            if not mesh.skin_vertices:
                bpy.ops.object.mode_set(mode="EDIT")
                bpy.ops.mesh.customdata_skin_add()
                bpy.ops.object.mode_set(mode="OBJECT")
            skin_vertices = mesh.skin_vertices[0].data
            for skin_vertex in skin_vertices:
                skin_vertex.radius = (args.line_thickness, args.line_thickness)
        except Exception as exc:
            print("警告：无法设置线条粗细，将使用默认值。", exc)

        bpy.ops.mesh.primitive_ico_sphere_add(
            subdivisions=1, radius=1.0, location=(0.0, 0.0, 0.0)
        )
        point_obj = bpy.context.object
        point_obj.name = "Point"
        point_obj.scale = (args.point_size, args.point_size, args.point_size)
        point_material = make_material("PointMat", parse_hex(args.point_color), emission=0.8)
        if point_obj.data.materials:
            point_obj.data.materials[0] = point_material
        else:
            point_obj.data.materials.append(point_material)
        point_obj.parent = line_obj
        line_obj.instance_type = "VERTS"
        main_obj = line_obj

    # 相机、灯光为可选；默认都不生成，只设置深色背景
    if args.with_camera:
        add_camera(args.world_size)
    if args.with_light:
        add_sun()
    world = bpy.data.worlds.new("World")
    bpy.context.scene.world = world
    if world.node_tree is None:
        world.use_nodes = True
    background_node = world.node_tree.nodes.get("Background")
    if background_node is not None:
        background_node.inputs[0].default_value = (
            *parse_hex(args.background_color),
            1.0,
        )
        background_node.inputs[1].default_value = 1.0

    # 可选：原图参考平面
    if args.image:
        try:
            add_image_plane(args.image, args.world_size)
        except Exception as exc:
            print("警告：无法添加参考图平面。", exc)

    bpy.ops.object.select_all(action="DESELECT")
    main_obj.select_set(True)
    bpy.context.view_layer.objects.active = main_obj

    bpy.ops.wm.save_as_mainfile(filepath=args.output)
    print("已保存：", args.output)

if __name__ == "__main__":
    main()
