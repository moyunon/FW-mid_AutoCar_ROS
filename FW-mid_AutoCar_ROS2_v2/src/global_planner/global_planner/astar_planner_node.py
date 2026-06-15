#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import os
import math
import heapq

import cv2
import yaml
import numpy as np

import rclpy
from rclpy.node import Node

from nav_msgs.msg import OccupancyGrid, Path
from nav_msgs.srv import GetPlan
from geometry_msgs.msg import PoseStamped, PoseArray
from visualization_msgs.msg import Marker, MarkerArray


class AStarPlanner(Node):
    def __init__(self):
        super().__init__('astar_planner_node')

        # ================= 参数声明 =================
        self.declare_parameter('map_yaml_path', '')

        self.declare_parameter('robot_length_m', 0.68)
        self.declare_parameter('robot_width_m', 0.55)

        # 静态密集障碍区识别参数
        self.declare_parameter('cluster_radius_px', 15)
        self.declare_parameter('enable_forbidden_zones', False)
        self.declare_parameter('min_cluster_area_px', 300)
        self.declare_parameter('max_cluster_area_px', 3000)
        self.declare_parameter('max_forbidden_width_m', 2.0)
        self.declare_parameter('max_forbidden_height_m', 2.0)

        # 动态障碍物 overlay 参数
        self.declare_parameter('enable_dynamic_overlay', True)
        self.declare_parameter('dynamic_obstacle_topic', '/local_planner/dynamic_obstacle_points')
        self.declare_parameter('dynamic_inflation_radius', 0.50)
        self.declare_parameter('dynamic_overlay_timeout', 2.0)

        map_yaml_path = str(self.get_parameter('map_yaml_path').value)

        self.robot_l = float(self.get_parameter('robot_length_m').value)
        self.robot_w = float(self.get_parameter('robot_width_m').value)

        self.cluster_px = int(self.get_parameter('cluster_radius_px').value)
        self.enable_forbidden_zones = bool(self.get_parameter('enable_forbidden_zones').value)
        self.min_cluster_area_px = int(self.get_parameter('min_cluster_area_px').value)
        self.max_cluster_area_px = int(self.get_parameter('max_cluster_area_px').value)
        self.max_forbidden_width_m = float(self.get_parameter('max_forbidden_width_m').value)
        self.max_forbidden_height_m = float(self.get_parameter('max_forbidden_height_m').value)

        self.enable_dynamic_overlay = bool(self.get_parameter('enable_dynamic_overlay').value)
        self.dynamic_obstacle_topic = str(self.get_parameter('dynamic_obstacle_topic').value)
        self.dynamic_inflation_radius = float(
            self.get_parameter('dynamic_inflation_radius').value
        )
        self.dynamic_overlay_timeout = float(
            self.get_parameter('dynamic_overlay_timeout').value
        )

        # ================= ROS 接口 =================
        self.map_pub = self.create_publisher(OccupancyGrid, '~/map', 1)
        self.costmap_pub = self.create_publisher(OccupancyGrid, '~/costmap', 10)
        self.path_pub = self.create_publisher(Path, '~/visual_plan', 1)
        self.zone_pub = self.create_publisher(MarkerArray, '~/forbidden_zones', 1)

        self.plan_srv = self.create_service(GetPlan, '~/get_plan', self.plan_cb)

        self.dynamic_points_sub = self.create_subscription(
            PoseArray,
            self.dynamic_obstacle_topic,
            self.dynamic_points_cb,
            1,
        )

        # ================= 地图处理 =================
        self.forbidden_rects = []
        self.dynamic_points_map = []
        self.last_dynamic_overlay_time = None

        self.grid_map = None
        self.static_costmap = None
        self.current_costmap = None

        self.load_and_process_map(map_yaml_path)

        self.create_timer(2.0, self.publish_visuals)

        self.get_logger().info(
            'A* planner ready. '
            f'dynamic_overlay={self.enable_dynamic_overlay}, '
            f'dynamic_topic={self.dynamic_obstacle_topic}, '
            f'dynamic_inflation_radius={self.dynamic_inflation_radius:.2f} m, '
            f'dynamic_overlay_timeout={self.dynamic_overlay_timeout:.2f} s'
        )

    # ───────────────────────── 地图处理 ─────────────────────────

    def load_and_process_map(self, yaml_path: str) -> None:
        if not yaml_path:
            raise RuntimeError('map_yaml_path is empty.')

        with open(yaml_path, 'r') as f:
            map_data = yaml.safe_load(f)

        self.resolution = float(map_data['resolution'])
        self.origin = map_data['origin']

        img_path = os.path.join(os.path.dirname(yaml_path), map_data['image'])
        img = cv2.imread(img_path, 0)
        if img is None:
            raise RuntimeError(f'Failed to read map image: {img_path}')

        img = cv2.flip(img, 0)
        self.height, self.width = img.shape

        # 原始静态栅格地图：黑色为障碍物
        self.grid_map = np.zeros_like(img, dtype=np.uint8)
        self.grid_map[img < 128] = 100

        # 可选：识别密集障碍区，生成 forbidden zones
        if self.enable_forbidden_zones:
            kernel = cv2.getStructuringElement(
                cv2.MORPH_RECT,
                (self.cluster_px, self.cluster_px),
            )
            dilated = cv2.dilate(self.grid_map, kernel)
            contours, _ = cv2.findContours(
                dilated,
                cv2.RETR_EXTERNAL,
                cv2.CHAIN_APPROX_SIMPLE,
            )

            for cnt in contours:
                area_px = cv2.contourArea(cnt)
                if area_px < self.min_cluster_area_px:
                    continue
                if area_px > self.max_cluster_area_px:
                    continue

                x, y, w, h = cv2.boundingRect(cnt)
                width_m = w * self.resolution
                height_m = h * self.resolution

                if width_m > self.max_forbidden_width_m:
                    continue
                if height_m > self.max_forbidden_height_m:
                    continue

                wx_min, wy_min = self.grid_to_world(x, y)
                wx_max, wy_max = self.grid_to_world(x + w, y + h)

                self.forbidden_rects.append((
                    min(wx_min, wx_max),
                    min(wy_min, wy_max),
                    max(wx_min, wx_max),
                    max(wy_min, wy_max),
                ))

        # 静态膨胀代价地图，只构建一次
        robot_radius_px = int(
            math.ceil(
                math.hypot(self.robot_l / 2.0, self.robot_w / 2.0)
                / self.resolution
            )
        )
        k_size = robot_radius_px * 2 + 1
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_size, k_size))

        self.static_costmap = cv2.dilate(self.grid_map, kernel)
        self.current_costmap = self.static_costmap.copy()

    # ───────────────────────── 动态障碍物 overlay ─────────────────────────

    def dynamic_points_cb(self, msg: PoseArray) -> None:
        frame = msg.header.frame_id.strip('/')

        if frame and frame != 'map':
            self.get_logger().warn(
                f'Dynamic obstacle points frame is {frame}, expected map. Ignore.',
                throttle_duration_sec=2.0,
            )
            return

        self.dynamic_points_map = [
            (float(p.position.x), float(p.position.y))
            for p in msg.poses
        ]
        self.last_dynamic_overlay_time = self.get_clock().now()

        self.current_costmap = self.build_working_costmap()

        if self.dynamic_points_map:
            self.get_logger().info(
                f'Received {len(self.dynamic_points_map)} dynamic obstacle points.',
                throttle_duration_sec=1.0,
            )
        else:
            self.get_logger().info(
                'Dynamic obstacle overlay cleared.',
                throttle_duration_sec=1.0,
            )

    def expire_dynamic_overlay_if_needed(self) -> None:
        if not self.dynamic_points_map:
            return

        if self.dynamic_overlay_timeout <= 0.0:
            return

        if self.last_dynamic_overlay_time is None:
            self.dynamic_points_map = []
            return

        age = (
            self.get_clock().now() - self.last_dynamic_overlay_time
        ).nanoseconds * 1e-9
        if age <= self.dynamic_overlay_timeout:
            return

        self.dynamic_points_map = []
        self.current_costmap = self.static_costmap.copy()
        self.get_logger().warn(
            'Dynamic obstacle overlay expired and was cleared.',
            throttle_duration_sec=1.0,
        )

    def build_working_costmap(self):
        """
        每次规划前复制静态 costmap，再叠加动态障碍物。
        不污染 static_costmap。
        """
        if self.static_costmap is None:
            return None

        self.expire_dynamic_overlay_if_needed()

        working = self.static_costmap.copy()

        if not self.enable_dynamic_overlay:
            return working

        if not self.dynamic_points_map:
            return working

        radius_px = int(math.ceil(self.dynamic_inflation_radius / self.resolution))
        radius_px = max(1, radius_px)

        for wx, wy in self.dynamic_points_map:
            gx, gy = self.world_to_grid(wx, wy)
            if not self.grid_in_bounds(gx, gy):
                continue

            cv2.circle(
                working,
                (gx, gy),
                radius_px,
                100,
                thickness=-1,
            )

        return working

    # ───────────────────────── A* 服务 ─────────────────────────

    def plan_cb(self, request, response):
        sx = request.start.pose.position.x
        sy = request.start.pose.position.y
        gx_w = request.goal.pose.position.x
        gy_w = request.goal.pose.position.y

        self.get_logger().info(
            f'Plan request: start=({sx:.2f},{sy:.2f}) '
            f'goal=({gx_w:.2f},{gy_w:.2f})'
        )

        start_g = self.world_to_grid(sx, sy)
        goal_g = self.world_to_grid(gx_w, gy_w)

        if not self.grid_in_bounds(*start_g):
            self.get_logger().warn('Start is out of map.')
            return response

        if not self.grid_in_bounds(*goal_g):
            self.get_logger().warn('Goal is out of map.')
            return response

        plan_costmap = self.build_working_costmap()
        if plan_costmap is None:
            self.get_logger().warn('Costmap is not ready.')
            return response

        self.current_costmap = plan_costmap

        path_grid = self.a_star(start_g, goal_g, plan_costmap)

        if not path_grid:
            self.get_logger().warn('A* failed: no path found.')
            return response

        path_msg = Path()
        path_msg.header.frame_id = 'map'
        path_msg.header.stamp = self.get_clock().now().to_msg()

        # 下采样，避免路径点太密
        step_size = 4
        sampled_path = path_grid[::step_size]
        if sampled_path[-1] != path_grid[-1]:
            sampled_path.append(path_grid[-1])

        for p in sampled_path:
            pose = PoseStamped()
            pose.header = path_msg.header
            wx, wy = self.grid_to_world(p[0], p[1])
            pose.pose.position.x = float(wx)
            pose.pose.position.y = float(wy)
            pose.pose.orientation.w = 1.0
            path_msg.poses.append(pose)

        response.plan = path_msg
        self.path_pub.publish(path_msg)

        self.get_logger().info(f'A* success: {len(path_msg.poses)} path poses.')
        return response

    def a_star(self, start, goal, costmap):
        open_set = []
        heapq.heappush(open_set, (0.0, start))

        came_from = {}
        g_score = {start: 0.0}

        motions = [
            (0, 1), (1, 0), (0, -1), (-1, 0),
            (1, 1), (1, -1), (-1, 1), (-1, -1),
        ]

        while open_set:
            _, curr = heapq.heappop(open_set)

            if curr == goal:
                path = [curr]
                while curr in came_from:
                    curr = came_from[curr]
                    path.append(curr)
                path.reverse()
                return path

            for dx, dy in motions:
                nb = (curr[0] + dx, curr[1] + dy)

                if not self.grid_in_bounds(nb[0], nb[1]):
                    continue

                if costmap[nb[1], nb[0]] > 50:
                    continue

                wx, wy = self.grid_to_world(nb[0], nb[1])
                if self.is_in_forbidden_zone(wx, wy):
                    continue

                new_g = g_score[curr] + math.hypot(dx, dy)

                if nb not in g_score or new_g < g_score[nb]:
                    came_from[nb] = curr
                    g_score[nb] = new_g
                    h = math.hypot(goal[0] - nb[0], goal[1] - nb[1])
                    heapq.heappush(open_set, (new_g + h, nb))

        return None

    # ───────────────────────── 坐标 / costmap 工具 ─────────────────────────

    def grid_in_bounds(self, gx: int, gy: int) -> bool:
        return 0 <= gx < self.width and 0 <= gy < self.height

    def grid_to_world(self, gx: int, gy: int):
        return (
            gx * self.resolution + self.origin[0],
            gy * self.resolution + self.origin[1],
        )

    def world_to_grid(self, wx: float, wy: float):
        return (
            int((wx - self.origin[0]) / self.resolution),
            int((wy - self.origin[1]) / self.resolution),
        )

    def is_in_forbidden_zone(self, wx, wy) -> bool:
        for x1, y1, x2, y2 in self.forbidden_rects:
            if x1 <= wx <= x2 and y1 <= wy <= y2:
                return True
        return False

    def _create_grid_msg(self, data_array):
        msg = OccupancyGrid()
        msg.header.frame_id = 'map'
        msg.header.stamp = self.get_clock().now().to_msg()

        msg.info.resolution = float(self.resolution)
        msg.info.width = int(self.width)
        msg.info.height = int(self.height)

        msg.info.origin.position.x = float(self.origin[0])
        msg.info.origin.position.y = float(self.origin[1])
        msg.info.origin.orientation.w = 1.0

        msg.data = data_array.astype(np.int8).flatten().tolist()
        return msg

    # ───────────────────────── 可视化 ─────────────────────────

    def publish_visuals(self):
        ma = MarkerArray()

        for i, (x1, y1, x2, y2) in enumerate(self.forbidden_rects):
            m = Marker()
            m.header.frame_id = 'map'
            m.header.stamp = self.get_clock().now().to_msg()
            m.ns = 'forbidden_zones'
            m.id = i
            m.type = Marker.CUBE
            m.action = Marker.ADD

            m.pose.position.x = float((x1 + x2) / 2.0)
            m.pose.position.y = float((y1 + y2) / 2.0)
            m.pose.position.z = 0.05
            m.pose.orientation.w = 1.0

            m.scale.x = float(abs(x2 - x1))
            m.scale.y = float(abs(y2 - y1))
            m.scale.z = 0.1

            m.color.r = 1.0
            m.color.g = 0.0
            m.color.b = 0.0
            m.color.a = 0.4

            ma.markers.append(m)

        self.zone_pub.publish(ma)

        if self.grid_map is not None:
            self.map_pub.publish(self._create_grid_msg(self.grid_map))

        if self.current_costmap is not None:
            self.costmap_pub.publish(self._create_grid_msg(self.current_costmap))


def main(args=None):
    rclpy.init(args=args)
    node = AStarPlanner()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
