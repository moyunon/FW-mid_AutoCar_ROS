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

                'control_rate': 10.0,
                'lookahead_distance': 0.75,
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

                # Dynamic obstacle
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
    ])
