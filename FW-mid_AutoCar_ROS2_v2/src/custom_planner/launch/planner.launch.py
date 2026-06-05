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

                # 关闭矩形禁行区，去掉大块红色区域
                'enable_forbidden_zones': False,

                # 下面这些参数只有 enable_forbidden_zones=True 时才生效
                'cluster_radius_px': 2,
                'min_cluster_area_px': 300,
                'max_cluster_area_px': 3000,
                'max_forbidden_width_m': 2.0,
                'max_forbidden_height_m': 2.0,

                # 保留机器人尺寸，用于 costmap 膨胀
                'robot_length_m': 0.68,
                'robot_width_m': 0.55,
            }],
        ),

        Node(
            package='custom_planner',
            executable='local_navigator_node',
            name='local_navigator_node',
            output='screen',
            parameters=[{
                'global_frame': 'map',
                'robot_frame': 'body',
                'costmap_topic': '/astar_planner_node/costmap',

                'max_vx': 0.25,
                'max_vy': 0.20,
                'max_wz': 0.6,

                'dwa_sim_time': 1.2,
                'dwa_dt': 0.1,
                'vx_samples': 7,
                'vy_samples': 7,
                'wz_samples': 9,

                'max_acc_v': 0.35,
                'max_acc_wz': 0.8,
                'allow_reverse': False,

                'path_weight': 2.5,
                'goal_weight': 1.0,
                'heading_weight': 0.6,
                'obstacle_weight': 3.0,
                'smooth_weight': 0.4,
                'speed_weight': 0.15,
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