# FW-mid AutoCar ROS

FW-mid AutoCar ROS is an autonomous navigation project for a FW-mid mobile robot. The repository contains both the ROS2 navigation stack and the ROS1 vehicle-side chassis control stack.

The ROS2 side integrates Livox MID360 LiDAR, FAST-LIO2 odometry, point-cloud relocalization, 2D A* global planning, dynamic obstacle handling, path post-processing, PID / Pure Pursuit path tracking, and UDP velocity command forwarding. The ROS1 side receives those UDP commands, converts them into FW-mid CAN control frames, and publishes chassis feedback topics.

The current main development target is a robust **4T4D mode** navigation pipeline:

```text
control output = vx + wz
vy = 0
```

The default tracking controller is currently a **PID x/y/yaw path follower**. Pure Pursuit is also implemented and can be enabled from launch parameters.

## Project Status

Current implemented features:

- Livox MID360 point cloud and IMU input.
- FAST-LIO2 ROS2 LiDAR-inertial odometry.
- PCD map relocalization with ICP.
- 2D occupancy-grid based global A* planner.
- Static obstacle inflation based on robot footprint.
- Dynamic obstacle detection from `/fastlio2/body_cloud`.
- Body-frame point cloud transformation into `base_link`.
- Ground filtering for dynamic obstacle detection.
- Dynamic obstacle costmap overlay and dynamic A* re-planning.
- Path post-processing:
  - shortcut smoothing
  - fixed-distance resampling
  - gradient smoothing
  - collision checking
  - center-difference yaw generation
- PID `x/y/yaw` path tracking for `vx + wz`.
- Optional Pure Pursuit controller.
- RViz visualization for maps, costmaps, dynamic obstacle points, markers, TF, and planned paths.
- UDP bridge from ROS2 `/cmd_vel` to the ROS1 vehicle computer.
- ROS1 UDP receiver for FW-mid command JSON.
- ROS1 SocketCAN driver for FW-mid chassis command and feedback.

## Repository Layout

```text
FW-mid_AutoCar_ROS
├── README.md
├── introduction/
│   ├── code_report.md
│   └── ppt_outline.md
├── FW-mid_AutoCar_ROS1_v2/
│   └── src/
│       └── fw_mid_ctrl/
│           ├── launch/
│           │   └── driver.launch
│           └── scripts/
│               ├── socket_receiver_node.py
│               └── can_driver_node.py
└── FW-mid_AutoCar_ROS2_v2/
    ├── src/
    │   ├── livox_ros_driver2/
    │   ├── fastlio2/
    │   ├── localizer/
    │   ├── global_planner/
    │   ├── local_planner/
    │   ├── controller/
    │   ├── cmd_vel_bridge/
    │   ├── common_utils/
    │   ├── interface/
    │   ├── pcd2grid/
    │   ├── pgo/
    │   └── hba/
    ├── install/
    ├── build/
    └── log/
```

> Note: ROS2 `build/`, `install/`, `log/` and ROS1 `build/`, `devel/` are generated directories and usually should not be committed to GitHub.

## Main ROS2 Packages

| Package | Language | Role |
|---|---|---|
| `livox_ros_driver2` | C++ | Livox MID360 driver. Publishes LiDAR and IMU data. |
| `fastlio2` | C++ | FAST-LIO2 LiDAR-inertial odometry. Publishes body/world clouds, odometry, and TF. |
| `localizer` | C++ | ICP relocalization against a PCD map. Publishes `map -> lidar`. |
| `global_planner` | Python | 2D A* global planner with static/dynamic costmap overlay. |
| `local_planner` | Python | Goal handling, dynamic obstacle layer, path post-processing, and path tracking. |
| `controller` | Python | PID and Pure Pursuit tracking controllers. |
| `cmd_vel_bridge` | Python | Sends `/cmd_vel` to the vehicle computer via UDP. |
| `common_utils` | Python | Shared math utilities and type aliases. |
| `interface` | ROS2 IDL | Custom services for relocalization, map saving, and status checking. |
| `pcd2grid` | C++/launch | PCD to 2D grid map conversion helper. |
| `pgo`, `hba` | C++ | Mapping, pose graph optimization, and map refinement modules. |

## Main ROS1 Package

| Package | Language | Role |
|---|---|---|
| `fw_mid_ctrl` | Python | Vehicle-side UDP receiver and SocketCAN driver. Receives ROS2 velocity commands, sends FW-mid CAN control frames, and publishes chassis feedback. |

## System Architecture

```text
Livox MID360
  ↓
livox_ros_driver2
  ↓ /livox/lidar, /livox/imu
fastlio2
  ↓ /fastlio2/body_cloud, /fastlio2/lio_odom
  ↓ TF: lidar -> body
localizer
  ↓ TF: map -> lidar
static TF
  ↓ TF: body -> base_link
global_planner
  ↓ /astar_planner_node/get_plan
local_planner
  ↓ /cmd_vel
cmd_vel_bridge
  ↓ UDP JSON: {"gear", "vx", "vy", "wz"}
ROS1 vehicle computer
  ↓ /fw_mid/command_dict
fw_mid_ctrl/can_driver_node.py
  ↓ SocketCAN: can0
FW-mid CAN bus
  ↓
FW-mid chassis
```

The project is therefore split into two runtime sides:

| Side | Workspace | Responsibility |
|---|---|---|
| ROS2 navigation computer | `FW-mid_AutoCar_ROS2_v2` | LiDAR input, localization, global planning, dynamic obstacle avoidance, trajectory tracking, `/cmd_vel` generation, UDP sending. |
| ROS1 vehicle computer | `FW-mid_AutoCar_ROS1_v2` | UDP command receiving, safety clamping, command timeout protection, CAN frame packing, chassis feedback parsing. |

## Coordinate Frames

Current TF chain:

```text
map -> lidar -> body -> base_link
```

Frame meaning:

- `map`: global map frame used by the 2D occupancy grid and A* planner.
- `lidar`: FAST-LIO2 local world frame.
- `body`: FAST-LIO2 body frame.
- `base_link`: robot ground-projection center; used for planning and control.

The current measured sensor mounting is:

```text
base_link -> body:
  translation = (0.37, 0.0, 0.78) m
  rotation    = pitch +45 deg around Y
```

Because FAST-LIO2 already publishes `lidar -> body`, the local planner launch publishes the inverse static transform:

```text
body -> base_link:
  translation ~= (0.28991, 0.0, -0.81317) m
  rotation    = pitch -45 deg
```

The local planner explicitly uses:

```python
robot_frame = "base_link"
planning_frame = "base_link"
```

This ensures that A* planning starts from the vehicle center rather than the LiDAR/IMU body point.

## Communication Topics and Services

### Sensor and Localization

| Node | Type | Name |
|---|---|---|
| `livox_ros_driver2_node` | pub | `/livox/lidar` |
| `livox_ros_driver2_node` | pub | `/livox/imu` |
| `fastlio2/lio_node` | sub | `/livox/lidar` |
| `fastlio2/lio_node` | sub | `/livox/imu` |
| `fastlio2/lio_node` | pub | `/fastlio2/body_cloud` |
| `fastlio2/lio_node` | pub | `/fastlio2/world_cloud` |
| `fastlio2/lio_node` | pub | `/fastlio2/lio_odom` |
| `fastlio2/lio_node` | tf | `lidar -> body` |
| `localizer/localizer_node` | sub | `/fastlio2/body_cloud` |
| `localizer/localizer_node` | sub | `/fastlio2/lio_odom` |
| `localizer/localizer_node` | srv | `/relocalize` |
| `localizer/localizer_node` | tf | `map -> lidar` |

### Planning and Control

| Node | Type | Name |
|---|---|---|
| `astar_planner_node` | srv | `/astar_planner_node/get_plan` |
| `astar_planner_node` | pub | `/astar_planner_node/map` |
| `astar_planner_node` | pub | `/astar_planner_node/costmap` |
| `astar_planner_node` | pub | `/astar_planner_node/visual_plan` |
| `astar_planner_node` | sub | `/local_planner/dynamic_obstacle_points` |
| `path_follower_node` | sub | `/goal_pose` |
| `path_follower_node` | sub | `/astar_planner_node/costmap` |
| `path_follower_node` | sub | `/astar_planner_node/map` |
| `path_follower_node` | sub | `/fastlio2/body_cloud` |
| `path_follower_node` | client | `/astar_planner_node/get_plan` |
| `path_follower_node` | pub | `/local_planner/global_plan` |
| `path_follower_node` | pub | `/local_planner/dynamic_obstacle_points` |
| `path_follower_node` | pub | `/dynamic_obstacles_markers` |
| `path_follower_node` | pub | `/cmd_vel` |
| `cmd_vel_udp_sender` | sub | `/cmd_vel` |

### ROS2 to ROS1 Chassis Link

ROS2 publishes standard velocity commands:

```text
/cmd_vel.linear.x   -> vx [m/s]
/cmd_vel.linear.y   -> vy [m/s], fixed to 0 in current 4T4D mode
/cmd_vel.angular.z  -> wz [rad/s]
```

`cmd_vel_bridge` clamps the command, converts `angular.z` from rad/s to degree/s, and sends compact UDP JSON:

```json
{"gear":6,"vx":0.120,"vy":0.000,"wz":8.500}
```

ROS1 vehicle-side communication:

| Node | Type | Name |
|---|---|---|
| `ros1_socket_receiver` | UDP in | `0.0.0.0:9999` by default |
| `ros1_socket_receiver` | pub | `/fw_mid/command_dict` |
| `fw_mid_can_driver` | sub | `/fw_mid/command_dict` |
| `fw_mid_can_driver` | CAN tx | extended CAN ID `0x18C4D1D0` |
| `fw_mid_can_driver` | CAN rx | `0x18C4D1EF`, `0x18C4E1EF`, `0x18C4DAEF` |
| `fw_mid_can_driver` | pub | `/fw_mid/feedback/velocity` |
| `fw_mid_can_driver` | pub | `/fw_mid/feedback/bms` |

Vehicle-side safety behavior:

- `can_driver_node.py` clamps `vx`, `vy`, and `wz` before packing CAN frames.
- If no command is received within `cmd_timeout`, it sends a stop command.
- Current first-stage test limits in `driver.launch` are conservative:

```xml
<arg name="max_vx" default="0.30"/>
<arg name="max_vy" default="0.00"/>
<arg name="max_wz" default="30.0"/>
<arg name="cmd_timeout" default="0.5"/>
<arg name="send_rate" default="20.0"/>
```

CAN command packing in `can_driver_node.py`:

```python
vx_raw = int(vx / 0.001)    # 0.001 m/s/bit
vy_raw = int(vy / 0.001)    # 0.001 m/s/bit
wz_raw = int(wz / 0.01)     # 0.01 degree/s/bit

payload |= (gear & 0x0F) << 0
payload |= (vx_u16 & 0xFFFF) << 4
payload |= (wz_u16 & 0xFFFF) << 20
payload |= (vy_u16 & 0xFFFF) << 36
payload |= (alive_counter & 0x0F) << 52
```

## Path Planning Pipeline

The global planner returns a raw A* path with only `x/y` points. The local planner then converts it into a trackable trajectory:

```text
A* raw x/y path
  -> shortcut
  -> resample
  -> gradient smoothing
  -> collision check
  -> center-difference yaw
  -> PathPoint(x, y, yaw)
  -> PID x/y/yaw tracking
```

Implementation files:

```text
src/local_planner/local_planner/path_processing.py
src/local_planner/local_planner/path_follower_node.py
```

Path point data structure:

```python
@dataclass
class PathPoint:
    x: float
    y: float
    yaw: float = 0.0
```

The path post-processing steps are enabled by default in:

```text
src/local_planner/launch/local_planner.launch.py
```

Key parameters:

```python
'path_enable_shortcut': True
'path_enable_smoothing': True
'path_resample_ds': 0.10
'path_smooth_weight_data': 0.20
'path_smooth_weight_smooth': 0.35
'path_smooth_max_iter': 80
'path_collision_check_step': 0.05
```

## Tracking Controller

The default tracking controller is PID:

```python
'tracking_controller': 'pid'
```

The PID controller uses `PathPoint(x, y, yaw)` and decomposes tracking error in the `base_link` frame:

```text
x_body error -> vx
y_body error -> wz correction
target yaw error -> wz correction
vy = 0
```

Core logic:

```python
x_body = cos(yaw) * dx + sin(yaw) * dy
y_body = -sin(yaw) * dx + cos(yaw) * dy

x_error = max(0.0, x_body)
lateral_error = atan2(y_body, max(0.05, x_body))
heading_error = normalize(target_yaw - robot_yaw)
yaw_error = heading_error + pid_kp_lateral * lateral_error

vx = pid_k_v * x_error + pid_ki_v * integral_x + pid_kd_v * derivative_x
wz = pid_kp_yaw * yaw_error + pid_ki_yaw * integral_yaw + pid_kd_yaw * derivative_yaw
vy = 0.0
```

Important PID parameters:

```python
'pid_kp_yaw': 1.10
'pid_ki_yaw': 0.00
'pid_kd_yaw': 0.25
'pid_kp_lateral': 0.80
'pid_k_v': 0.55
'pid_ki_v': 0.00
'pid_kd_v': 0.00
'pid_max_vx': 0.28
'pid_max_wz': 0.22
```

Pure Pursuit is also available. To use it, change:

```python
'tracking_controller': 'pure_pursuit'
```

## Dynamic Obstacle Avoidance

Dynamic obstacle processing is implemented in:

```text
src/local_planner/local_planner/dynamic_obstacle_layer.py
```

Input cloud:

```text
/fastlio2/body_cloud
```

Processing pipeline:

```text
body_cloud
  -> transform to base_link
  -> x/y/z crop
  -> ground filtering
  -> downsample
  -> cluster filtering
  -> current marker visualization
  -> map-frame dynamic obstacle history
  -> /local_planner/dynamic_obstacle_points
```

The global planner subscribes to `/local_planner/dynamic_obstacle_points` and overlays the dynamic obstacles onto the costmap with a circular inflation radius:

```python
'dynamic_inflation_radius': 0.5
'dynamic_overlay_timeout': 2.0
```

The local planner can keep moving slowly during dynamic A* re-planning:

```python
'dynamic_keep_moving_during_replan': True
'dynamic_replan_slow_vx_limit': 0.08
'dynamic_replan_slow_wz_limit': 0.12
```

Emergency stop currently uses the `center_envelope` mode:

```python
'emergency_stop_mode': 'center_envelope'
'dynamic_center_stop_radius': 0.45
```

This means the robot stops only when the dynamic obstacle envelope approaches the `base_link` reference point, reducing false stops caused by a rectangular emergency region touching a side obstacle.

## Requirements

ROS2 navigation computer:

```text
Ubuntu 22.04
ROS2 Humble
Python 3
C++17
```

Main dependencies:

- ROS2 Humble desktop packages
- PCL
- Eigen3
- yaml-cpp
- OpenCV
- Sophus
- GTSAM
- Livox-SDK2
- livox_ros_driver2

ROS1 vehicle computer:

```text
Ubuntu 20.04
ROS1 Noetic
Python 3
SocketCAN
python-can
```

Typical system dependencies:

```bash
sudo apt update
sudo apt install -y \
  python3-colcon-common-extensions \
  ros-humble-tf2-tools \
  ros-humble-rviz2 \
  ros-humble-pcl-conversions \
  libpcl-dev \
  libeigen3-dev \
  libyaml-cpp-dev \
  libopencv-dev
```

Some mapping packages may additionally require GTSAM and Sophus. See:

```text
FW-mid_AutoCar_ROS2_v2/src/README.md
```

## Build

### Build ROS2 Navigation Workspace

```bash
cd ~/moyu_proj/FW-mid_AutoCar_ROS/FW-mid_AutoCar_ROS2_v2
source /opt/ros/humble/setup.bash
colcon build
source install/setup.bash
```

To rebuild only the navigation control packages after editing:

```bash
colcon build --packages-select controller local_planner
source install/setup.bash
```

### Build ROS1 Vehicle Workspace

On the vehicle computer:

```bash
cd ~/moyu_proj/FW-mid_AutoCar_ROS/FW-mid_AutoCar_ROS1_v2
source /opt/ros/noetic/setup.bash
catkin_make
source devel/setup.bash
```

Install the Python CAN dependency if needed:

```bash
pip3 install python-can
```

## Run

The full system needs the ROS1 vehicle-side driver and the ROS2 navigation stack. Open a new terminal for each step.

### 0. Start ROS1 vehicle-side UDP and CAN driver

On the vehicle computer:

```bash
cd ~/moyu_proj/FW-mid_AutoCar_ROS/FW-mid_AutoCar_ROS1_v2
source /opt/ros/noetic/setup.bash
source devel/setup.bash
roslaunch fw_mid_ctrl driver.launch \
  can_interface:=can0 \
  bind_port:=9999 \
  allowed_sender_ip:=<ROS2_NAVIGATION_COMPUTER_IP>
```

If the CAN interface is not up, configure it according to the chassis CAN bitrate. Example:

```bash
sudo ip link set can0 up type can bitrate 500000
```

For offline planning tests, this ROS1 step can be skipped; in that case do not start `cmd_vel_bridge`.

### ROS2 terminal setup

Open a new terminal for each step, and run this first:

```bash
cd ~/moyu_proj/FW-mid_AutoCar_ROS/FW-mid_AutoCar_ROS2_v2
source install/setup.bash
```

### 1. Start Livox MID360 driver

```bash
ros2 launch livox_ros_driver2 rviz_MID360_launch.py
```

Check:

```bash
ros2 topic hz /livox/lidar
ros2 topic hz /livox/imu
```

### 2. Start FAST-LIO2

```bash
ros2 run fastlio2 lio_node --ros-args \
  -p config_path:=$(pwd)/src/fastlio2/config/lio.yaml
```

Check:

```bash
ros2 topic hz /fastlio2/body_cloud
ros2 topic hz /fastlio2/lio_odom
ros2 run tf2_ros tf2_echo lidar body
```

### 3. Start relocalization node

```bash
ros2 run localizer localizer_node --ros-args \
  -p config_path:=$(pwd)/src/localizer/config/localizer.yaml
```

Load the underground PCD map:

```bash
ros2 service call /relocalize interface/srv/Relocalize "{
  pcd_path: '$(pwd)/src/hba/maps/underground/map.pcd',
  x: 0.0,
  y: 0.0,
  z: 0.0,
  yaw: 0.0,
  pitch: 0.0,
  roll: 0.0
}"
```

Check:

```bash
ros2 run tf2_ros tf2_echo map lidar
```

### 4. Start global planner and RViz

```bash
ros2 launch global_planner global_planner.launch.py
```

This starts:

```text
/astar_planner_node
rviz2
```

### 5. Start local planner

```bash
ros2 launch local_planner local_planner.launch.py
```

Check:

```bash
ros2 run tf2_ros tf2_echo map base_link
ros2 run tf2_ros tf2_echo body base_link
ros2 topic echo /cmd_vel
```

### 6. Start UDP velocity bridge

Default vehicle IP in the launch file:

```text
192.168.93.55
```

Start bridge:

```bash
ros2 launch cmd_vel_bridge cmd_vel_bridge.launch.py
```

Or specify the ROS1 vehicle computer IP:

```bash
ros2 launch cmd_vel_bridge cmd_vel_bridge.launch.py vehicle_ip:=192.168.93.55 vehicle_port:=9999
```

### 7. Send a navigation goal

In RViz:

```text
Fixed Frame = map
Tool = 2D Goal Pose
Topic = /goal_pose
```

Click a reachable goal in the map.

## Recommended Runtime Order

```text
0. ROS1 vehicle computer: fw_mid_ctrl driver.launch
1. ROS2 navigation computer: livox_ros_driver2
2. fastlio2
3. localizer
4. /relocalize service call
5. global_planner
6. local_planner
7. cmd_vel_bridge
8. RViz 2D Goal Pose
```

If you only want to debug planning and `/cmd_vel` without moving the robot, do not start `cmd_vel_bridge`.

## Debug Commands

TF:

```bash
ros2 run tf2_ros tf2_echo map base_link
ros2 run tf2_ros tf2_echo body base_link
ros2 run tf2_tools view_frames
```

Sensor and odometry:

```bash
ros2 topic hz /livox/lidar
ros2 topic hz /livox/imu
ros2 topic hz /fastlio2/body_cloud
ros2 topic hz /fastlio2/lio_odom
```

Planning:

```bash
ros2 service list | grep get_plan
ros2 topic echo /local_planner/global_plan
ros2 topic echo /astar_planner_node/costmap
```

Dynamic obstacles:

```bash
ros2 topic echo /local_planner/dynamic_obstacle_points
ros2 topic echo /dynamic_obstacles_markers
```

Control:

```bash
ros2 topic echo /cmd_vel
```

ROS1 vehicle-side command and feedback:

```bash
rostopic echo /fw_mid/command_dict
rostopic echo /fw_mid/feedback/velocity
rostopic echo /fw_mid/feedback/bms
```

SocketCAN:

```bash
ip link show can0
candump can0
```

Network link from ROS2 to ROS1:

```bash
ping <ROS1_VEHICLE_COMPUTER_IP>
```

## Important Parameters

### Local Planner

File:

```text
FW-mid_AutoCar_ROS2_v2/src/local_planner/launch/local_planner.launch.py
```

Controller:

```python
'tracking_controller': 'pid'
```

Path post-processing:

```python
'path_enable_shortcut': True
'path_enable_smoothing': True
'path_resample_ds': 0.10
```

Dynamic obstacle detection:

```python
'dynamic_x_max': 3.0
'dynamic_y_abs': 1.5
'dynamic_ground_z_max': 0.08
'dynamic_detect_x_max': 2.0
'dynamic_detect_y_abs': 0.7
```

Emergency stop:

```python
'emergency_stop_mode': 'center_envelope'
'dynamic_center_stop_radius': 0.45
```

### Global Planner

File:

```text
FW-mid_AutoCar_ROS2_v2/src/global_planner/launch/global_planner.launch.py
```

Dynamic obstacle overlay:

```python
'dynamic_inflation_radius': 0.5
'dynamic_overlay_timeout': 2.0
```

Robot footprint:

```python
'robot_length_m': 0.68
'robot_width_m': 0.55
```

### ROS1 Vehicle Driver

File:

```text
FW-mid_AutoCar_ROS1_v2/src/fw_mid_ctrl/launch/driver.launch
```

UDP receiver:

```xml
<arg name="bind_ip" default="0.0.0.0"/>
<arg name="bind_port" default="9999"/>
<arg name="allowed_sender_ip" default=""/>
```

CAN driver safety limits:

```xml
<arg name="can_interface" default="can0"/>
<arg name="max_vx" default="0.30"/>
<arg name="max_vy" default="0.00"/>
<arg name="max_wz" default="30.0"/>
<arg name="cmd_timeout" default="0.5"/>
<arg name="send_rate" default="20.0"/>
```

## Documentation

Additional project summaries are available in:

```text
introduction/code_report.md
introduction/ppt_outline.md
```

These files include a detailed code report and a classroom presentation outline.

## Notes Before Uploading to GitHub

Recommended `.gitignore` entries:

```gitignore
FW-mid_AutoCar_ROS2_v2/build/
FW-mid_AutoCar_ROS2_v2/install/
FW-mid_AutoCar_ROS2_v2/log/
FW-mid_AutoCar_ROS1_v2/build/
FW-mid_AutoCar_ROS1_v2/devel/
*.pyc
__pycache__/
.vscode/
```

Large map files such as `.pcd` and `.pgm` may significantly increase repository size. If needed, store large maps with Git LFS or provide download links instead.

## Acknowledgements

This project builds on and adapts ideas/tools from:

- FAST-LIO2
- Livox ROS Driver 2
- PCL
- ROS2 Navigation concepts
- BLAM / HBA related map optimization ideas

## License

No license file is currently provided. Add a license before publishing if the project is intended for public reuse.
