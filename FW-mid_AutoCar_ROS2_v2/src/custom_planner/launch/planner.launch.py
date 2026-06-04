import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description():
    pkg_dir = get_package_share_directory('custom_planner')

    map_yaml = os.path.join(
        pkg_dir,
        'maps',
        'underground',
        'map_2d.yaml'
    )

    rviz_config = os.path.join(
        pkg_dir,
        'rviz',
        'default.rviz'
    )

    vehicle_ip_arg = DeclareLaunchArgument(
        'vehicle_ip',
        default_value='192.168.93.55',
        description='Vehicle computer IP address in the LAN',
    )

    vehicle_port_arg = DeclareLaunchArgument(
        'vehicle_port',
        default_value='9999',
        description='Vehicle UDP receiver port',
    )

    return LaunchDescription([
        vehicle_ip_arg,
        vehicle_port_arg,

        Node(
            package='custom_planner',
            executable='astar_node',
            name='astar_planner_node',
            output='screen',
            parameters=[{
                'map_yaml_path': map_yaml,
                'cluster_radius_px': 18,
            }],
        ),

        Node(
            package='custom_planner',
            executable='local_navigator_node',
            name='local_navigator_node',
            output='screen',
            parameters=[{
                'global_frame': 'map',
                'robot_frame': 'base_link',
                'max_vx': 0.25,
                'max_vy': 0.25,
                'max_wz': 0.6,
                'lookahead_distance': 0.5,
                'goal_tolerance': 0.20,
            }],
        ),

        Node(
            package='custom_planner',
            executable='cmd_vel_udp_sender',
            name='cmd_vel_udp_sender',
            output='screen',
            parameters=[{
                'target_ip': LaunchConfiguration('vehicle_ip'),
                'target_port': LaunchConfiguration('vehicle_port'),
                'max_vx': 0.5,
                'max_vy': 0.5,
                'max_wz_rad': 0.8,
                'drive_gear': 6,
                'zero_gear': 6,
            }],
        ),

        Node(
            package='rviz2',
            executable='rviz2',
            name='rviz2',
            output='screen',
            arguments=['-d', rviz_config],
        ),
    ])