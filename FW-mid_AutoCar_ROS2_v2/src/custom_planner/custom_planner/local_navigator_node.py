#!/usr/bin/env python3
import rclpy
from rclpy.node import Node
from geometry_msgs.msg import PoseStamped
from nav_msgs.msg import Path
from nav_msgs.srv import GetPlan
from sensor_msgs.msg import PointCloud2
import sensor_msgs_py.point_cloud2 as pc2
import math
import numpy as np
from std_msgs.msg import String
import json

class LocalNavigator(Node):
    def __init__(self):
        super().__init__('local_navigator_node')
        
        self.declare_parameter('robot_length', 0.68)
        self.declare_parameter('robot_width', 0.55)
        
        self.L, self.W = self.get_parameter('robot_length').value, self.get_parameter('robot_width').value
        
        self.cmd_pub = self.create_publisher(String, '/fw_mid/command_dict', 10)
        self.goal_sub = self.create_subscription(PoseStamped, '/goal_pose', self.goal_cb, 1)
        self.plan_client = self.create_client(GetPlan, '/astar_planner_node/get_plan')
        
        self.global_path = []
        self.current_pose = (0.0, 0.0, 0.0)
        self.create_timer(0.1, self.control_loop)

    def goal_cb(self, msg):
        req = GetPlan.Request()
        req.start.pose.position.x, req.start.pose.position.y = self.current_pose[0], self.current_pose[1]
        req.goal = msg
        self.plan_client.call_async(req).add_done_callback(self.plan_res_cb)

    def plan_res_cb(self, future):
        res = future.result()
        if res and res.plan.poses:
            self.global_path = [(p.pose.position.x, p.pose.position.y) for p in res.plan.poses]
            self.get_logger().info("成功获取全局路径点。")

    def control_loop(self):
        if not self.global_path: return
        target = self.global_path[min(5, len(self.global_path)-1)]
        
        # 此处简化为直接向目标移动，实际可结合 DWA
        dx, dy = target[0]-self.current_pose[0], target[1]-self.current_pose[1]
        dist = math.hypot(dx, dy)
        
        if dist < 0.1:
            self.global_path.pop(0)
            vx, vy = 0.0, 0.0
        else:
            vx = min(0.5, dist) # [cite: 515]
            vy = 0.0
            
        self.publish_cmd(vx, vy, 0.0)

    def publish_cmd(self, vx, vy, wz):
        gear = 1 if vx==0 and vy==0 else 6
        cmd = {"gear": gear, "vx": round(vx,2), "vy": round(vy,2), "wz": round(wz,2)}
        msg = String(); msg.data = json.dumps(cmd)
        self.cmd_pub.publish(msg)

def main():
    rclpy.init(); rclpy.spin(LocalNavigator()); rclpy.shutdown()
if __name__ == '__main__': main()