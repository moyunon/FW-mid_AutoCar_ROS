from launch import LaunchDescription
from launch_ros.actions import Node


def generate_launch_description():
    return LaunchDescription([
        Node(
            package='local_planner',
            executable='path_follower_node',
            name='path_follower_node',
            output='screen',
            parameters=[{
                'global_frame': 'map',
                'robot_frame': 'body',

                'cmd_vel_topic': '/cmd_vel',
                'plan_topic': '/local_planner/global_plan',
                'planner_service': '/astar_planner_node/get_plan',
                'costmap_topic': '/astar_planner_node/costmap',
                'static_map_topic': '/astar_planner_node/map',

                'control_rate': 10.0,
                'lookahead_distance': 0.65,
                'waypoint_tolerance': 0.25,
                'goal_tolerance': 0.35,
                'max_vx': 0.30,
                'max_wz': 0.22,

                # PID controller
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

                # Dynamic obstacle cloud input
                'enable_dynamic_obstacles': True,
                'dynamic_cloud_topic': '/fastlio2/body_cloud',
                'dynamic_obstacle_timeout': 0.5,

                # Raw cloud crop range in body frame
                'dynamic_x_min': -0.3,
                'dynamic_x_max': 2.0,
                'dynamic_y_abs': 1.0,
                'dynamic_z_min': -0.3,
                'dynamic_z_max': 1.0,
                'dynamic_ground_filter_enabled': True,
                'dynamic_ground_z_max': 0.45,
                'dynamic_point_step': 5,
                'dynamic_max_points': 120,
                'dynamic_cluster_distance': 0.35,

                # Emergency stop rectangle, independent safety layer
                'dynamic_emergency_stop': True,
                'emergency_x_min': 0.0,
                'emergency_x_max': 0.50,
                'emergency_y_abs': 0.38,

                # New A* dynamic obstacle avoidance
                'dynamic_avoidance_mode': 'astar_replan',
                'dynamic_stop_distance': 0.50,
                'dynamic_detect_x_min': 0.0,
                'dynamic_detect_x_max': 2.0,
                'dynamic_detect_y_abs': 0.55,
                'dynamic_min_obstacle_points': 5,
                'dynamic_confirm_frames': 3,
                'dynamic_center_stable_dist': 0.25,
                'dynamic_exit_clearance': 0.30,
                'dynamic_static_filter_enabled': True,
                'dynamic_static_filter_radius': 0.18,
                'dynamic_static_filter_threshold': 50,

                # Dynamic obstacle history window
                'dynamic_history_window_sec': 10.0,
                'dynamic_history_publish_resolution': 0.10,
                'dynamic_history_max_publish_points': 1200,

                # Dynamic A* replan trigger
                'dynamic_astar_replan_period': 1.0,
                'dynamic_obstacle_update_dist': 0.30,
                'dynamic_obstacle_points_topic': '/local_planner/dynamic_obstacle_points',

                # Current-frame dynamic obstacle marker
                'dynamic_marker_topic': '/dynamic_obstacles_markers',
                'dynamic_marker_frame': 'map',
                'dynamic_marker_max_points': 300,
                'dynamic_marker_z': 0.08,
                'dynamic_marker_point_size': 0.08,
            }],
        ),
    ])
