#!/usr/bin/env python3
import rclpy
from rclpy.node import Node
from nav_msgs.msg import OccupancyGrid, Path
from nav_msgs.srv import GetPlan
from geometry_msgs.msg import PoseStamped, Point
from visualization_msgs.msg import Marker, MarkerArray
import yaml
import cv2
import numpy as np
import heapq
import os
import math

class AStarPlanner(Node):
    def __init__(self):
        super().__init__('astar_planner_node')
        
        # ================= 参数声明 =================
        self.declare_parameter('map_yaml_path', '')
        self.declare_parameter('robot_length_m', 0.68) # 车长 [cite: 90, 513]
        self.declare_parameter('robot_width_m', 0.55)  # 车宽 [cite: 90, 513]
        # 密集区域聚合像素半径 (控制黑点多近会被连成一块)
        self.declare_parameter('cluster_radius_px', 15) 
        self.declare_parameter('enable_forbidden_zones', False)
        self.declare_parameter('min_cluster_area_px', 300)
        self.declare_parameter('max_cluster_area_px', 3000)
        self.declare_parameter('max_forbidden_width_m', 2.0)
        self.declare_parameter('max_forbidden_height_m', 2.0)
        
        map_yaml_path = self.get_parameter('map_yaml_path').value
        self.robot_l = self.get_parameter('robot_length_m').value
        self.robot_w = self.get_parameter('robot_width_m').value
        self.cluster_px = self.get_parameter('cluster_radius_px').value
        self.enable_forbidden_zones = bool(self.get_parameter('enable_forbidden_zones').value)
        self.min_cluster_area_px = int(self.get_parameter('min_cluster_area_px').value)
        self.max_cluster_area_px = int(self.get_parameter('max_cluster_area_px').value)
        self.max_forbidden_width_m = float(self.get_parameter('max_forbidden_width_m').value)
        self.max_forbidden_height_m = float(self.get_parameter('max_forbidden_height_m').value)
        # ================= 接口定义 =================
        # 发布地图、成本地图、路径、禁止区域
        self.map_pub = self.create_publisher(OccupancyGrid, '~/map', 1)
        self.costmap_pub = self.create_publisher(OccupancyGrid, '~/costmap', 10)
        self.path_pub = self.create_publisher(Path, '~/visual_plan', 1)
        self.zone_pub = self.create_publisher(MarkerArray, '~/forbidden_zones', 1)
        
        # 服务：输入起点终点，输出路径
        self.plan_srv = self.create_service(GetPlan, '~/get_plan', self.plan_cb)
        
        # ================= 地图处理 =================
        self.forbidden_rects = [] # 存储(min_x, min_y, max_x, max_y)世界坐标
        self.load_and_process_map(map_yaml_path)
        
        # 创建一个定时器，每 2.0 秒执行一次 publish_visuals 函数，持续刷新可视化画面
        self.create_timer(2.0, self.publish_visuals)
        self.get_logger().info("高级 A* 规划服务已启动，密集区已锁定。")

    def load_and_process_map(self, yaml_path):
        # 打开并读取 YAML 描述文件（包含地图分辨率、起点坐标等信息）
        with open(yaml_path, 'r') as f:
            map_data = yaml.safe_load(f)
        self.resolution = map_data['resolution'] # 地图分辨率
        self.origin = map_data['origin'] # 地图左下角在真实世界中的坐标
        img = cv2.flip(cv2.imread(os.path.join(os.path.dirname(yaml_path), map_data['image']), 0), 0)
        self.height, self.width = img.shape

        # 1. 基础栅格化
        self.grid_map = np.zeros_like(img, dtype=np.uint8)
        self.grid_map[img < 128] = 100
        
        # 2. 识别密集区域：膨胀+闭运算
        if self.enable_forbidden_zones:
            kernel = cv2.getStructuringElement(
                cv2.MORPH_RECT,
                (self.cluster_px, self.cluster_px)
            )
            dilated = cv2.dilate(self.grid_map, kernel)
            contours, _ = cv2.findContours(
                dilated,
                cv2.RETR_EXTERNAL,
                cv2.CHAIN_APPROX_SIMPLE
            )

            for cnt in contours:
                area_px = cv2.contourArea(cnt)

                # 太小的是噪点，太大的通常是墙体/边界连通成的大轮廓
                if area_px < self.min_cluster_area_px:
                    continue
                if area_px > self.max_cluster_area_px:
                    continue

                x, y, w, h = cv2.boundingRect(cnt)

                width_m = w * self.resolution
                height_m = h * self.resolution

                # 过滤过宽/过高的矩形，避免生成覆盖整张地图的大红块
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
                    max(wy_min, wy_max)
                ))
        
        # 3. 构建用于 A* 的膨胀代价地图
        robot_radius_px = int(math.ceil(math.hypot(self.robot_l/2, self.robot_w/2) / self.resolution))
        k_size = robot_radius_px * 2 + 1
        self.costmap = cv2.dilate(self.grid_map, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_size, k_size)))

    def is_in_forbidden_zone(self, wx, wy):
        """ 检查世界坐标点是否在红色大禁止区内 """
        for (x1, y1, x2, y2) in self.forbidden_rects:
            if x1 <= wx <= x2 and y1 <= wy <= y2: return True
        return False

    def plan_cb(self, request, response):
        self.get_logger().info(f"收到请求: 从({request.start.pose.position.x:.2f})到({request.goal.pose.position.x:.2f})")
        start_g = self.world_to_grid(request.start.pose.position.x, request.start.pose.position.y)
        goal_g = self.world_to_grid(request.goal.pose.position.x, request.goal.pose.position.y)
        
        path_grid = self.a_star(start_g, goal_g)
        if path_grid:
            path_msg = Path()
            path_msg.header.frame_id = 'map'
            path_msg.header.stamp = self.get_clock().now().to_msg()
            
            # ================== 修改这里：定义步长 ==================
            # 假设你的地图分辨率是 0.05m，step_size = 4 意味着大约每 0.2m 采一个点
            step_size = 4 
            
            # 使用 Python 切片语法进行下采样
            sampled_path = path_grid[::step_size]
            
            # 确保绝对包含真正的终点，防止下采样把终点漏掉
            if sampled_path[-1] != path_grid[-1]:
                sampled_path.append(path_grid[-1])
                
            for p in sampled_path:
                pose = PoseStamped()
                pose.header = path_msg.header
                wx, wy = self.grid_to_world(p[0], p[1])
                pose.pose.position.x = wx
                pose.pose.position.y = wy
                # 如果你需要计算偏航角，也可以在这里加
                path_msg.poses.append(pose)
            # =======================================================

            response.plan = path_msg
            self.path_pub.publish(path_msg)
        return response

    def a_star(self, start, goal):
        open_set = []
        heapq.heappush(open_set, (0, start))
        came_from = {}
        g_score = {start: 0}
        
        while open_set:
            _, curr = heapq.heappop(open_set)
            if curr == goal:
                path = []
                while curr in came_from:
                    path.append(curr); curr = came_from[curr]
                return path[::-1]
            
            for dx, dy in [(0,1),(1,0),(0,-1),(-1,0),(1,1),(1,-1),(-1,1),(-1,-1)]:
                neighbor = (curr[0]+dx, curr[1]+dy)
                if not (0<=neighbor[0]<self.width and 0<=neighbor[1]<self.height): continue
                if self.costmap[neighbor[1], neighbor[0]] > 50: continue
                
                # 额外逻辑：检查中心点是否进入了大禁止矩形
                wx, wy = self.grid_to_world(neighbor[0], neighbor[1])
                if self.is_in_forbidden_zone(wx, wy): continue
                
                new_g = g_score[curr] + math.hypot(dx, dy)
                if neighbor not in g_score or new_g < g_score[neighbor]:
                    came_from[neighbor] = curr
                    g_score[neighbor] = new_g
                    h = math.hypot(goal[0]-neighbor[0], goal[1]-neighbor[1])
                    heapq.heappush(open_set, (new_g + h, neighbor))
        return None

    def grid_to_world(self, gx, gy):
        return (gx * self.resolution + self.origin[0], gy * self.resolution + self.origin[1])
    def world_to_grid(self, wx, wy):
        return (int((wx - self.origin[0])/self.resolution), int((wy - self.origin[1])/self.resolution))

    def publish_visuals(self):
        # 发布禁止区 Marker
        ma = MarkerArray()
        for i, (x1, y1, x2, y2) in enumerate(self.forbidden_rects):
            m = Marker()
            m.header.frame_id = "map"
            m.id = i
            m.type = Marker.CUBE
            m.action = Marker.ADD
            m.pose.position.x = (x1 + x2) / 2
            m.pose.position.y = (y1 + y2) / 2
            m.scale.x = abs(x2 - x1)
            m.scale.y = abs(y2 - y1)
            m.scale.z = 0.1
            m.color.r, m.color.a = 1.0, 0.4 # 大红色，透明度0.4
            ma.markers.append(m)
        self.zone_pub.publish(ma)
        def create_grid_msg(data_array):
            msg = OccupancyGrid()
            msg.header.frame_id = 'map'  # 關鍵：必須與 RViz 的 Fixed Frame 一致
            msg.header.stamp = self.get_clock().now().to_msg()
            msg.info.resolution = float(self.resolution)
            msg.info.width = self.width
            msg.info.height = self.height
            msg.info.origin.position.x = self.origin[0]
            msg.info.origin.position.y = self.origin[1]
            msg.info.origin.orientation.w = 1.0
            # 轉換為 int8 列表
            msg.data = data_array.astype(np.int8).flatten().tolist()
            return msg
        if hasattr(self, 'grid_map'):
            self.map_pub.publish(create_grid_msg(self.grid_map))
        if hasattr(self, 'costmap'):
            self.costmap_pub.publish(create_grid_msg(self.costmap))

def main():
    rclpy.init(); rclpy.spin(AStarPlanner()); rclpy.shutdown()
if __name__ == '__main__': main()