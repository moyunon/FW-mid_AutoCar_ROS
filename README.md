# FW-mid_AutoCar_ROS

本项目用于 FW-mid 小车的雷达定位、路径规划、速度控制与底盘通信。

## 1. 总体架构

```text
ROS2 电脑端 Ubuntu 22.04
  Livox MID360
    ↓
  livox_ros_driver2
    ↓
  fastlio2 / localizer / pgo / hba
    ↓
  pcd2grid 生成 2D 栅格地图
    ↓
  global_planner 全局 A* 规划
    ↓
  local_planner 路径跟踪
    ↓
  /cmd_vel
    ↓
  cmd_vel_bridge UDP 下发

ROS1 车机端 Ubuntu 20.04
  socket_receiver_node.py 接收 UDP
    ↓
  /fw_mid/command_dict
    ↓
  can_driver_node.py
    ↓
  CAN
    ↓
  FW-mid 底盘
