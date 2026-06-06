#!/usr/bin/env bash
set -euo pipefail

if [ ! -d "FW-mid_AutoCar_ROS1_v2" ] || [ ! -d "FW-mid_AutoCar_ROS2_v2" ]; then
  echo "请在 FW-mid_AutoCar_ROS 仓库根目录运行本脚本"
  exit 1
fi

echo "=== 1. 写入 .gitignore，忽略 ROS 编译生成目录 ==="
cat > .gitignore <<'EOF'
# ROS / colcon / catkin generated files
build/
devel/
install/
log/

# Python cache
__pycache__/
*.py[cod]
*.pyo

# ROS runtime
.ros/
*.bag
*.db3

# Editor / system
.vscode/
.idea/
.DS_Store
EOF


echo "=== 2. 修复 ROS1 driver.launch，改成 ROS1 XML launch ==="
cat > FW-mid_AutoCar_ROS1_v2/src/fw_mid_ctrl/launch/driver.launch <<'EOF'
<launch>
  <!-- CAN interface on vehicle computer -->
  <arg name="can_interface" default="can0"/>

  <!-- UDP receiver config -->
  <arg name="bind_ip" default="0.0.0.0"/>
  <arg name="bind_port" default="9999"/>
  <arg name="allowed_sender_ip" default=""/>

  <!-- Safety limits for first-stage vehicle tests -->
  <arg name="max_vx" default="0.30"/>
  <arg name="max_vy" default="0.00"/>
  <arg name="max_wz" default="30.0"/>
  <arg name="cmd_timeout" default="0.5"/>
  <arg name="send_rate" default="20.0"/>

  <node pkg="fw_mid_ctrl"
        type="socket_receiver_node.py"
        name="ros1_socket_receiver"
        output="screen">
    <param name="bind_ip" value="$(arg bind_ip)"/>
    <param name="bind_port" value="$(arg bind_port)"/>
    <param name="allowed_sender_ip" value="$(arg allowed_sender_ip)"/>
  </node>

  <node pkg="fw_mid_ctrl"
        type="can_driver_node.py"
        name="fw_mid_can_driver"
        output="screen">
    <param name="can_interface" value="$(arg can_interface)"/>
    <param name="max_vx" value="$(arg max_vx)"/>
    <param name="max_vy" value="$(arg max_vy)"/>
    <param name="max_wz" value="$(arg max_wz)"/>
    <param name="cmd_timeout" value="$(arg cmd_timeout)"/>
    <param name="send_rate" value="$(arg send_rate)"/>
  </node>
</launch>
EOF

echo "=== 3. 删除错误的 ROS1 driver.launch.py，避免误用 ROS2 launch 写法 ==="
if [ -f FW-mid_AutoCar_ROS1_v2/src/fw_mid_ctrl/launch/driver.launch.py ]; then
  git rm -f FW-mid_AutoCar_ROS1_v2/src/fw_mid_ctrl/launch/driver.launch.py 2>/dev/null || rm -f FW-mid_AutoCar_ROS1_v2/src/fw_mid_ctrl/launch/driver.launch.py
fi


echo "=== 4. 暂时关闭 local_planner 默认动态避障，先跑静态闭环 ==="
python3 - <<'PY'
from pathlib import Path

p = Path("FW-mid_AutoCar_ROS2_v2/src/local_planner/launch/local_planner.launch.py")
if not p.exists():
    raise FileNotFoundError(p)

s = p.read_text()

s = s.replace("'enable_dynamic_obstacles': True,", "'enable_dynamic_obstacles': False,")
s = s.replace("'dynamic_avoidance_mode': 'local_replan',", "'dynamic_avoidance_mode': 'off',")

p.write_text(s)
print("patched:", p)
PY


echo "=== 5. 重写根 README.md，明确当前项目主线 ==="
cat > README.md <<'EOF'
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
