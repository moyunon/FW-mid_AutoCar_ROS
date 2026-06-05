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

                'controller_type': 'pid',   # pid / dwa

                'cmd_vel_topic': '/cmd_vel',
                'plan_topic': '/local_navigator/global_plan',
                'planner_service': '/astar_planner_node/get_plan',
                'costmap_topic': '/astar_planner_node/costmap',

                'control_rate': 10.0,
                'lookahead_distance': 0.75,
                'waypoint_tolerance': 0.25,
                'goal_tolerance': 0.35,

                # FW-mid 4T4D 模式：只用 vx + wz，不用 vy
                'max_vx': 0.30,
                'max_vy': 0.0,
                'max_wz': 0.22,

                # 保留 DWA 参数，controller_type='dwa' 时才主要使用
                'dwa_sim_time': 1.0,
                'dwa_dt': 0.1,
                'vx_samples': 9,
                'vy_samples': 1,
                'wz_samples': 5,

                'max_acc_v': 0.45,
                'max_acc_wz': 0.25,
                'allow_reverse': False,

                'path_weight': 2.5,
                'goal_weight': 1.0,
                'heading_weight': 0.08,
                'obstacle_weight': 1.5,
                'smooth_weight': 0.8,
                'speed_weight': 0.8,

                # PID controller 参数
                'pid_kp_yaw': 1.10,
                'pid_ki_yaw': 0.00,
                'pid_kd_yaw': 0.25,

                'pid_k_v': 0.55,
                'pid_min_vx': 0.04,
                'pid_max_vx': 0.28,
                'pid_max_wz': 0.22,

                'pid_yaw_deadband': 0.035,
                'pid_integral_limit': 0.4,

                'pid_slowdown_yaw': 0.75,
                'pid_stop_rotate_yaw': 1.35,
                'pid_approach_dist': 0.80,

                'pid_accel_limit_v': 0.35,
                'pid_accel_limit_wz': 0.40,

                'pid_deadband_v': 0.015,
                'pid_deadband_wz': 0.025,

                # 先关闭动态避障，等 PID 稳定后再打开
                'enable_dynamic_obstacles': True,
                'dynamic_cloud_topic': '/fastlio2/body_cloud',
                'dynamic_obstacle_timeout': 0.5,
                'dynamic_x_min': -0.3,
                'dynamic_x_max': 2.0,
                'dynamic_y_abs': 1.0,
                'dynamic_z_min': -0.3,
                'dynamic_z_max': 1.0,
                'dynamic_point_step': 5,
                'dynamic_max_points': 120,
                'dynamic_collision_radius': 0.42,
                'dynamic_influence_distance': 0.85,
                'dynamic_obstacle_weight': 4.0,
                'dynamic_emergency_stop': True,
                'emergency_x_min': 0.0,
                'emergency_x_max': 0.45,
                'emergency_y_abs': 0.38,

                'dynamic_avoidance_mode': 'local_replan',
                'avoid_far_x': 0.90,
                'avoid_near_x': 0.55,
                'avoid_critical_x': 0.32,
                'avoid_turn_yaw_thresh': 0.35,
                'local_replan_clear_delay_sec': 1.0,

                'local_replan_lateral_offset': 0.85,
                'local_replan_forward_margin': 0.80,
                'local_replan_rejoin_distance': 1.30,
                'local_replan_min_obstacle_points': 10,
                'local_replan_hold_sec': 3.0,
                'local_replan_update_period': 1.0,

                'dynamic_marker_topic': '/dynamic_obstacles_markers',
                'dynamic_marker_frame': 'map',
                'dynamic_marker_max_points': 300,
                'dynamic_marker_z': 0.08,
                'dynamic_marker_point_size': 0.08,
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

                # 最后一层保护：不允许发送 vy
                'max_vx': 0.5,
                'max_vy': 0.0,
                'max_wz_rad': 0.8,

                # gear=6 对应 4T4D 档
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