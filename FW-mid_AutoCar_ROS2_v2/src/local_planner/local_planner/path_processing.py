#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import math
from dataclasses import dataclass
from typing import Callable, Iterable, List, Optional, Sequence, Tuple

from geometry_msgs.msg import PoseStamped
from nav_msgs.msg import Path

Point2D = Tuple[float, float]
CollisionChecker = Callable[[float, float], bool]


@dataclass
class PathPoint:
    x: float
    y: float
    yaw: float = 0.0


def yaw_to_quaternion(yaw: float):
    class Quaternion:
        x = 0.0
        y = 0.0
        z = 0.0
        w = 1.0

    q = Quaternion()
    half = 0.5 * yaw
    q.z = math.sin(half)
    q.w = math.cos(half)
    return q


def poses_to_xy(path_msg: Path) -> List[Point2D]:
    return [
        (float(p.pose.position.x), float(p.pose.position.y))
        for p in path_msg.poses
    ]


def path_points_to_xy(path: Sequence[PathPoint]) -> List[Point2D]:
    return [(p.x, p.y) for p in path]


def distance(a: Point2D, b: Point2D) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def path_length(points: Sequence[Point2D]) -> float:
    return sum(distance(points[i - 1], points[i]) for i in range(1, len(points)))


def segment_collision_free(
    a: Point2D,
    b: Point2D,
    is_occupied: Optional[CollisionChecker],
    step: float,
) -> bool:
    if is_occupied is None:
        return True

    length = distance(a, b)
    samples = max(1, int(math.ceil(length / max(step, 1e-3))))

    for i in range(samples + 1):
        t = i / samples
        x = a[0] + (b[0] - a[0]) * t
        y = a[1] + (b[1] - a[1]) * t
        if is_occupied(x, y):
            return False

    return True


def path_collision_free(
    points: Sequence[Point2D],
    is_occupied: Optional[CollisionChecker],
    step: float,
) -> bool:
    if is_occupied is None:
        return True

    return all(
        segment_collision_free(points[i - 1], points[i], is_occupied, step)
        for i in range(1, len(points))
    )


def shortcut_path(
    points: Sequence[Point2D],
    is_occupied: Optional[CollisionChecker],
    check_step: float,
    max_skip: int = 80,
) -> List[Point2D]:
    if len(points) <= 2:
        return list(points)

    result = [points[0]]
    i = 0

    while i < len(points) - 1:
        farthest = len(points) - 1
        if max_skip > 0:
            farthest = min(farthest, i + max_skip)

        j = farthest
        while j > i + 1:
            if segment_collision_free(points[i], points[j], is_occupied, check_step):
                break
            j -= 1

        result.append(points[j])
        i = j

    return result


def resample_path(points: Sequence[Point2D], ds: float) -> List[Point2D]:
    if len(points) <= 1:
        return list(points)

    ds = max(ds, 1e-3)
    result = [points[0]]
    carry = 0.0

    for i in range(1, len(points)):
        x0, y0 = points[i - 1]
        x1, y1 = points[i]
        seg_len = math.hypot(x1 - x0, y1 - y0)
        if seg_len < 1e-6:
            continue

        dist = ds - carry
        while dist <= seg_len:
            t = dist / seg_len
            result.append((x0 + (x1 - x0) * t, y0 + (y1 - y0) * t))
            dist += ds

        carry = seg_len - (dist - ds)

    if distance(result[-1], points[-1]) > 1e-6:
        result.append(points[-1])

    return result


def smooth_path_gradient(
    points: Sequence[Point2D],
    is_occupied: Optional[CollisionChecker],
    check_step: float,
    weight_data: float,
    weight_smooth: float,
    max_iter: int,
    tolerance: float,
) -> List[Point2D]:
    if len(points) <= 2:
        return list(points)

    original = [(float(x), float(y)) for x, y in points]
    smooth = [list(p) for p in original]

    for _ in range(max(0, max_iter)):
        change = 0.0

        for i in range(1, len(smooth) - 1):
            old_x, old_y = smooth[i]

            new_x = old_x
            new_y = old_y

            new_x += weight_data * (original[i][0] - new_x)
            new_y += weight_data * (original[i][1] - new_y)

            new_x += weight_smooth * (smooth[i - 1][0] + smooth[i + 1][0] - 2.0 * new_x)
            new_y += weight_smooth * (smooth[i - 1][1] + smooth[i + 1][1] - 2.0 * new_y)

            prev_pt = (smooth[i - 1][0], smooth[i - 1][1])
            next_pt = (smooth[i + 1][0], smooth[i + 1][1])
            candidate = (new_x, new_y)

            if not segment_collision_free(prev_pt, candidate, is_occupied, check_step):
                continue
            if not segment_collision_free(candidate, next_pt, is_occupied, check_step):
                continue

            smooth[i][0] = new_x
            smooth[i][1] = new_y
            change += abs(new_x - old_x) + abs(new_y - old_y)

        if change < tolerance:
            break

    smoothed = [(p[0], p[1]) for p in smooth]
    if not path_collision_free(smoothed, is_occupied, check_step):
        return list(points)

    return smoothed


def compute_center_diff_yaw(points: Sequence[Point2D]) -> List[PathPoint]:
    if not points:
        return []

    result: List[PathPoint] = []
    n = len(points)

    for i, (x, y) in enumerate(points):
        if n == 1:
            yaw = 0.0
        elif i == 0:
            dx = points[1][0] - points[0][0]
            dy = points[1][1] - points[0][1]
            yaw = math.atan2(dy, dx)
        elif i == n - 1:
            dx = points[-1][0] - points[-2][0]
            dy = points[-1][1] - points[-2][1]
            yaw = math.atan2(dy, dx)
        else:
            dx = points[i + 1][0] - points[i - 1][0]
            dy = points[i + 1][1] - points[i - 1][1]
            yaw = math.atan2(dy, dx)

        result.append(PathPoint(float(x), float(y), yaw))

    return result


def process_path(
    raw_points: Sequence[Point2D],
    *,
    enable_shortcut: bool,
    enable_smoothing: bool,
    resample_ds: float,
    smooth_weight_data: float,
    smooth_weight_smooth: float,
    smooth_max_iter: int,
    smooth_tolerance: float,
    collision_check_step: float,
    is_occupied: Optional[CollisionChecker],
) -> List[PathPoint]:
    points = [(float(x), float(y)) for x, y in raw_points]
    if len(points) <= 1:
        return compute_center_diff_yaw(points)

    if enable_shortcut and is_occupied is not None:
        points = shortcut_path(points, is_occupied, collision_check_step)

    points = resample_path(points, resample_ds)

    if enable_smoothing and is_occupied is not None:
        points = smooth_path_gradient(
            points,
            is_occupied,
            collision_check_step,
            smooth_weight_data,
            smooth_weight_smooth,
            smooth_max_iter,
            smooth_tolerance,
        )
        points = resample_path(points, resample_ds)

    return compute_center_diff_yaw(points)


def path_to_ros_msg(
    points: Iterable[PathPoint],
    frame_id: str,
    stamp,
) -> Path:
    msg = Path()
    msg.header.frame_id = frame_id
    msg.header.stamp = stamp

    for point in points:
        pose = PoseStamped()
        pose.header = msg.header
        pose.pose.position.x = float(point.x)
        pose.pose.position.y = float(point.y)
        pose.pose.position.z = 0.0

        q = yaw_to_quaternion(point.yaw)
        pose.pose.orientation.x = q.x
        pose.pose.orientation.y = q.y
        pose.pose.orientation.z = q.z
        pose.pose.orientation.w = q.w

        msg.poses.append(pose)

    return msg
