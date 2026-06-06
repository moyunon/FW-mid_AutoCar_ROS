"""
Top-level bringup: launches the full autonomous navigation stack.

Usage:
  ros2 launch bringup.launch.py vehicle_ip:=192.168.93.55

Packages launched:
  global_planner  — A* path planning + RViz
  local_planner   — path following + dynamic obstacle avoidance
  cmd_vel_bridge  — /cmd_vel → UDP → chassis
  fw_mid_ctrl     — CAN bus feedback (separate: ros2 launch fw_mid_ctrl driver.launch.py)
"""

import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description():
    vehicle_ip_arg = DeclareLaunchArgument(
        'vehicle_ip', default_value='192.168.93.55',
        description='Vehicle computer IP',
    )
    vehicle_port_arg = DeclareLaunchArgument(
        'vehicle_port', default_value='9999',
        description='Vehicle UDP port',
    )

    # ── Global planner (A*) + RViz ──
    global_planner_launch = IncludeLaunchDescription(
        PythonLaunchDescriptionSource([
            os.path.join(
                get_package_share_directory('global_planner'),
                'launch', 'global_planner.launch.py',
            )
        ]),
    )

    # ── Local planner (path following + obstacles) ──
    local_planner_launch = IncludeLaunchDescription(
        PythonLaunchDescriptionSource([
            os.path.join(
                get_package_share_directory('local_planner'),
                'launch', 'local_planner.launch.py',
            )
        ]),
    )

    # ── Cmd_vel → UDP bridge ──
    cmd_vel_bridge_launch = IncludeLaunchDescription(
        PythonLaunchDescriptionSource([
            os.path.join(
                get_package_share_directory('cmd_vel_bridge'),
                'launch', 'cmd_vel_bridge.launch.py',
            )
        ]),
        launch_arguments={
            'vehicle_ip': LaunchConfiguration('vehicle_ip'),
            'vehicle_port': LaunchConfiguration('vehicle_port'),
        }.items(),
    )

    return LaunchDescription([
        vehicle_ip_arg,
        vehicle_port_arg,
        global_planner_launch,
        local_planner_launch,
        cmd_vel_bridge_launch,
    ])
