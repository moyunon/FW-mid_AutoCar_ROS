#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Dynamic obstacle layer for local navigation.

Input:
  PointCloud2 in robot/body frame, recommended:
    /fastlio2/body_cloud

Output:
  1. emergency stop decision
  2. trajectory collision cost for DWA / MPC / PID safety layer

The module is intentionally independent from a specific controller.
"""

import math
from typing import List

from sensor_msgs.msg import PointCloud2
from sensor_msgs_py import point_cloud2
from rclpy.time import Time
from rclpy.qos import qos_profile_sensor_data
from visualization_msgs.msg import Marker, MarkerArray
from geometry_msgs.msg import Point

from common_utils import Point2D, Pose2D


class DynamicObstacleLayer:
    def __init__(self, node, robot_frame: str = "body") -> None:
        self.node = node
        self.robot_frame = robot_frame.strip("/")

        # 开关
        self.node.declare_parameter("enable_dynamic_obstacles", False)

        # 点云输入，建议使用 FAST-LIO 的 body_cloud，因为它通常已经在 body 坐标系下
        self.node.declare_parameter("dynamic_cloud_topic", "/fastlio2/body_cloud")
        self.node.declare_parameter("dynamic_transform_cloud_to_robot", True)

        # 点云有效时间，超过这个时间认为动态障碍物信息过期
        self.node.declare_parameter("dynamic_obstacle_timeout", 0.5)

        # 点云裁剪范围，单位 m，基于 robot_frame / body 坐标系
        self.node.declare_parameter("dynamic_x_min", -0.3)
        self.node.declare_parameter("dynamic_x_max", 2.0)
        self.node.declare_parameter("dynamic_y_abs", 1.0)
        self.node.declare_parameter("dynamic_z_min", -0.3)
        self.node.declare_parameter("dynamic_z_max", 1.0)
        self.node.declare_parameter("dynamic_ground_filter_enabled", True)
        self.node.declare_parameter("dynamic_ground_z_max", 0.05)

        # 点云降采样，避免 DWA 每个控制周期计算量太大
        self.node.declare_parameter("dynamic_point_step", 5)
        self.node.declare_parameter("dynamic_max_points", 120)
        self.node.declare_parameter("dynamic_cluster_distance", 0.35)

        # 轨迹碰撞半径和影响距离
        self.node.declare_parameter("dynamic_collision_radius", 0.42)
        self.node.declare_parameter("dynamic_influence_distance", 0.85)
        self.node.declare_parameter("dynamic_obstacle_weight", 4.0)

        # 前方紧急停车区域
        self.node.declare_parameter("dynamic_emergency_stop", True)
        self.node.declare_parameter("emergency_stop_mode", "rectangle")
        self.node.declare_parameter("dynamic_center_stop_radius", 0.45)
        self.node.declare_parameter("emergency_x_min", 0.0)
        self.node.declare_parameter("emergency_x_max", 0.45)
        self.node.declare_parameter("emergency_y_abs", 0.38)

        # RViz visualization
        self.node.declare_parameter("dynamic_marker_topic", "/dynamic_obstacles_markers")
        self.node.declare_parameter("dynamic_marker_frame", "map")
        self.node.declare_parameter("dynamic_marker_max_points", 300)
        self.node.declare_parameter("dynamic_marker_z", 0.08)
        self.node.declare_parameter("dynamic_marker_point_size", 0.08)

        self.enabled = bool(self.node.get_parameter("enable_dynamic_obstacles").value)
        self.cloud_topic = str(self.node.get_parameter("dynamic_cloud_topic").value)
        self.transform_cloud_to_robot = bool(
            self.node.get_parameter("dynamic_transform_cloud_to_robot").value
        )
        self.timeout = float(self.node.get_parameter("dynamic_obstacle_timeout").value)

        self.x_min = float(self.node.get_parameter("dynamic_x_min").value)
        self.x_max = float(self.node.get_parameter("dynamic_x_max").value)
        self.y_abs = float(self.node.get_parameter("dynamic_y_abs").value)
        self.z_min = float(self.node.get_parameter("dynamic_z_min").value)
        self.z_max = float(self.node.get_parameter("dynamic_z_max").value)
        self.ground_filter_enabled = bool(
            self.node.get_parameter("dynamic_ground_filter_enabled").value
        )
        self.ground_z_max = float(self.node.get_parameter("dynamic_ground_z_max").value)

        self.point_step = max(1, int(self.node.get_parameter("dynamic_point_step").value))
        self.max_points = max(10, int(self.node.get_parameter("dynamic_max_points").value))
        self.cluster_distance = float(self.node.get_parameter("dynamic_cluster_distance").value)

        self.collision_radius = float(self.node.get_parameter("dynamic_collision_radius").value)
        self.influence_distance = float(self.node.get_parameter("dynamic_influence_distance").value)
        self.weight = float(self.node.get_parameter("dynamic_obstacle_weight").value)

        self.use_emergency_stop = bool(self.node.get_parameter("dynamic_emergency_stop").value)
        self.emergency_stop_mode = str(
            self.node.get_parameter("emergency_stop_mode").value
        ).strip().lower()
        if self.emergency_stop_mode in ("center", "point"):
            self.emergency_stop_mode = "center_envelope"
        if self.emergency_stop_mode not in ("rectangle", "center_envelope"):
            self.node.get_logger().warn(
                f"Unknown emergency_stop_mode={self.emergency_stop_mode}. "
                "Fallback to rectangle."
            )
            self.emergency_stop_mode = "rectangle"
        self.center_stop_radius = max(
            0.0,
            float(self.node.get_parameter("dynamic_center_stop_radius").value),
        )
        self.emergency_x_min = float(self.node.get_parameter("emergency_x_min").value)
        self.emergency_x_max = float(self.node.get_parameter("emergency_x_max").value)
        self.emergency_y_abs = float(self.node.get_parameter("emergency_y_abs").value)

        self.marker_topic = str(self.node.get_parameter("dynamic_marker_topic").value)
        self.marker_frame = str(self.node.get_parameter("dynamic_marker_frame").value)
        self.marker_max_points = int(self.node.get_parameter("dynamic_marker_max_points").value)
        self.marker_z = float(self.node.get_parameter("dynamic_marker_z").value)
        self.marker_point_size = float(self.node.get_parameter("dynamic_marker_point_size").value)

        self.tf_buffer = getattr(self.node, "tf_buffer", None)
        self.obstacle_center_map = None

        self.marker_pub = self.node.create_publisher(
            MarkerArray,
            self.marker_topic,
            1,
        )

        self.local_points: List[Point2D] = []
        self.map_points: List[Point2D] = []
        self.last_update_time = None

        if self.enabled:
            self.sub = self.node.create_subscription(
                PointCloud2,
                self.cloud_topic,
                self.cloud_cb,
                qos_profile_sensor_data,
            )
            self.node.get_logger().info(
                f"Dynamic obstacle layer enabled. cloud_topic={self.cloud_topic}, "
                f"robot_frame={self.robot_frame}, "
                f"transform_cloud_to_robot={self.transform_cloud_to_robot}, "
                f"emergency_stop_mode={self.emergency_stop_mode}, "
                f"center_stop_radius={self.center_stop_radius:.2f}"
            )
        else:
            self.sub = None
            self.node.get_logger().info("Dynamic obstacle layer disabled.")

    def lookup_cloud_to_robot_transform(self, cloud_frame: str):
        if not cloud_frame or cloud_frame == self.robot_frame:
            return None

        if not self.transform_cloud_to_robot:
            self.node.get_logger().warn(
                f"Dynamic cloud frame is '{cloud_frame}', expected '{self.robot_frame}'. "
                f"Skip this cloud because transform_cloud_to_robot is disabled.",
                throttle_duration_sec=2.0,
            )
            return False

        if self.tf_buffer is None:
            self.node.get_logger().warn(
                "Dynamic cloud transform requested but node has no tf_buffer.",
                throttle_duration_sec=2.0,
            )
            return False

        try:
            return self.tf_buffer.lookup_transform(
                self.robot_frame,
                cloud_frame,
                Time(),
            )
        except Exception as exc:
            self.node.get_logger().warn(
                f"Cannot transform dynamic cloud {cloud_frame}->{self.robot_frame}: {exc}",
                throttle_duration_sec=2.0,
            )
            return False

    @staticmethod
    def transform_point(x: float, y: float, z: float, transform):
        if transform is None:
            return x, y, z

        q = transform.transform.rotation
        t = transform.transform.translation

        # Quaternion rotate vector, then translate.
        uv_x = q.y * z - q.z * y
        uv_y = q.z * x - q.x * z
        uv_z = q.x * y - q.y * x

        uuv_x = q.y * uv_z - q.z * uv_y
        uuv_y = q.z * uv_x - q.x * uv_z
        uuv_z = q.x * uv_y - q.y * uv_x

        rx = x + 2.0 * (q.w * uv_x + uuv_x) + t.x
        ry = y + 2.0 * (q.w * uv_y + uuv_y) + t.y
        rz = z + 2.0 * (q.w * uv_z + uuv_z) + t.z
        return rx, ry, rz

    def cloud_cb(self, msg: PointCloud2) -> None:
        frame = msg.header.frame_id.strip("/")

        cloud_to_robot = self.lookup_cloud_to_robot_transform(frame)
        if cloud_to_robot is False:
            return

        pts: List[Point2D] = []
        i = 0
        cropped_count = 0
        ground_filtered_count = 0
        z_min_seen = float("inf")
        z_max_seen = float("-inf")

        for p in point_cloud2.read_points(
            msg,
            field_names=("x", "y", "z"),
            skip_nans=True,
        ):
            if i % self.point_step != 0:
                i += 1
                continue
            i += 1

            try:
                x = float(p[0])
                y = float(p[1])
                z = float(p[2])
            except Exception:
                x = float(p["x"])
                y = float(p["y"])
                z = float(p["z"])

            x, y, z = self.transform_point(x, y, z, cloud_to_robot)

            if x < self.x_min or x > self.x_max:
                continue
            if abs(y) > self.y_abs:
                continue
            if z < self.z_min or z > self.z_max:
                continue

            cropped_count += 1
            z_min_seen = min(z_min_seen, z)
            z_max_seen = max(z_max_seen, z)

            if self.ground_filter_enabled and z <= self.ground_z_max:
                ground_filtered_count += 1
                continue

            pts.append((x, y))

            if len(pts) >= self.max_points:
                break

        self.local_points = pts
        self.last_update_time = self.node.get_clock().now()

        if ground_filtered_count > 0 and not pts:
            self.node.get_logger().info(
                f"Dynamic cloud ground-filtered: cropped={cropped_count}, "
                f"removed_ground={ground_filtered_count}, kept=0, "
                f"z_range=[{z_min_seen:.2f}, {z_max_seen:.2f}], "
                f"ground_z_max={self.ground_z_max:.2f}",
                throttle_duration_sec=2.0,
            )

    def is_fresh(self) -> bool:
        if not self.enabled:
            return False
        if self.last_update_time is None:
            return False

        age = (self.node.get_clock().now() - self.last_update_time).nanoseconds * 1e-9
        return age <= self.timeout

    def update_map_points(self, robot_pose: Pose2D) -> None:
        """
        Convert current local obstacle points from robot frame to map frame.

        robot_pose:
        x, y, yaw in map frame
        """
        self.map_points = []
        self.obstacle_center_map = None

        if not self.enabled or not self.is_fresh():
            self.publish_markers()
            return

        rx, ry, yaw = robot_pose
        c = math.cos(yaw)
        s = math.sin(yaw)

        for lx, ly in self.local_points:
            mx = rx + c * lx - s * ly
            my = ry + s * lx + c * ly
            self.map_points.append((mx, my))

        if self.map_points:
            cx = sum(p[0] for p in self.map_points) / len(self.map_points)
            cy = sum(p[1] for p in self.map_points) / len(self.map_points)
            self.obstacle_center_map = (cx, cy)

        self.publish_markers()

    def publish_markers(self) -> None:
        """
        Publish dynamic obstacle points in map frame for RViz.
        """
        ma = MarkerArray()

        stamp = self.node.get_clock().now().to_msg()

        # Clear old markers first.
        clear_marker = Marker()
        clear_marker.header.frame_id = self.marker_frame
        clear_marker.header.stamp = stamp
        clear_marker.ns = "dynamic_obstacles"
        clear_marker.id = 0
        clear_marker.action = Marker.DELETEALL
        ma.markers.append(clear_marker)

        if not self.map_points:
            self.marker_pub.publish(ma)
            return

        # 1. Obstacle point projection
        points_marker = Marker()
        points_marker.header.frame_id = self.marker_frame
        points_marker.header.stamp = stamp
        points_marker.ns = "dynamic_obstacles"
        points_marker.id = 1
        points_marker.type = Marker.POINTS
        points_marker.action = Marker.ADD
        points_marker.pose.orientation.w = 1.0

        points_marker.scale.x = self.marker_point_size
        points_marker.scale.y = self.marker_point_size
        points_marker.scale.z = self.marker_point_size

        # orange
        points_marker.color.r = 1.0
        points_marker.color.g = 0.55
        points_marker.color.b = 0.0
        points_marker.color.a = 0.90

        for x, y in self.map_points[:self.marker_max_points]:
            p = Point()
            p.x = float(x)
            p.y = float(y)
            p.z = float(self.marker_z)
            points_marker.points.append(p)

        ma.markers.append(points_marker)

        # 2. Obstacle center marker
        if self.obstacle_center_map is not None:
            cx, cy = self.obstacle_center_map

            center_marker = Marker()
            center_marker.header.frame_id = self.marker_frame
            center_marker.header.stamp = stamp
            center_marker.ns = "dynamic_obstacles"
            center_marker.id = 2
            center_marker.type = Marker.SPHERE
            center_marker.action = Marker.ADD
            center_marker.pose.position.x = float(cx)
            center_marker.pose.position.y = float(cy)
            center_marker.pose.position.z = float(self.marker_z + 0.08)
            center_marker.pose.orientation.w = 1.0

            center_marker.scale.x = 0.18
            center_marker.scale.y = 0.18
            center_marker.scale.z = 0.18

            # red
            center_marker.color.r = 1.0
            center_marker.color.g = 0.0
            center_marker.color.b = 0.0
            center_marker.color.a = 0.95

            ma.markers.append(center_marker)

        self.marker_pub.publish(ma)

    def should_emergency_stop(self) -> bool:
        """
        Check the independent close-range safety stop.

        rectangle:
          Stop when obstacle points enter a small rectangle in front of robot.

        center_envelope:
          Stop when the robot reference point enters the obstacle envelope.
          In robot_frame this is equivalent to an obstacle point being within
          center_stop_radius of (0, 0). The emergency_x_min guard keeps this as
          a forward-driving safety stop and avoids reacting to tiny rear points.
        This is independent from DWA and can be reused by PID / MPC later.
        """
        if not self.enabled or not self.use_emergency_stop or not self.is_fresh():
            return False

        if self.emergency_stop_mode == "center_envelope":
            radius2 = self.center_stop_radius * self.center_stop_radius
            if radius2 <= 0.0:
                return False
            for x, y in self.local_points:
                if x >= self.emergency_x_min and x * x + y * y <= radius2:
                    return True
            return False

        for x, y in self.local_points:
            if self.emergency_x_min <= x <= self.emergency_x_max and abs(y) <= self.emergency_y_abs:
                return True

        return False

    def largest_cluster_indices(self, points: List[Point2D]) -> List[int]:
        if not points:
            return []

        max_dist = max(0.05, self.cluster_distance)
        max_dist2 = max_dist * max_dist
        visited = [False] * len(points)
        best = []

        for start_idx in range(len(points)):
            if visited[start_idx]:
                continue

            stack = [start_idx]
            visited[start_idx] = True
            cluster = []

            while stack:
                idx = stack.pop()
                cluster.append(idx)
                px, py = points[idx]

                for nb_idx, (qx, qy) in enumerate(points):
                    if visited[nb_idx]:
                        continue
                    dx = px - qx
                    dy = py - qy
                    if dx * dx + dy * dy <= max_dist2:
                        visited[nb_idx] = True
                        stack.append(nb_idx)

            if len(cluster) > len(best):
                best = cluster

        return best

    def trajectory_cost(self, traj) -> float:
        """
        Dynamic obstacle cost for a candidate trajectory.

        traj:
          list of (x, y, yaw) in map frame

        Return:
          0.0 ~ 1.0 normal cost
          inf if collision
        """
        if not self.enabled or not self.is_fresh():
            return 0.0

        if not self.map_points:
            return 0.0

        min_dist = float("inf")

        for x, y, _ in traj:
            for ox, oy in self.map_points:
                d = math.hypot(x - ox, y - oy)
                if d < min_dist:
                    min_dist = d

                if d <= self.collision_radius:
                    return float("inf")

        if min_dist >= self.influence_distance:
            return 0.0

        denom = max(1e-3, self.influence_distance - self.collision_radius)
        return (self.influence_distance - min_dist) / denom
