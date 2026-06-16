# FW-mid AutoCar ROS2 项目代码报告

## 1. 项目概述

本项目面向 FW-mid 小车，实现从 Livox MID360 雷达感知、FAST-LIO2 激光惯性里程计、点云重定位、二维栅格地图全局规划、动态障碍物检测、路径后处理、Pure Pursuit / PID 路径跟踪，到 `/cmd_vel` 下发的完整 ROS2 自动导航链路。

当前重点优化目标为：

- 使用 `base_link` 作为车体地面投影中心，作为规划和控制的参考点。
- 固定采用 FW-mid 4T4D 模式，即控制量只使用 `vx + wz`，不使用横移 `vy`。
- 对临时静止障碍物进行检测、代价地图叠加、动态 A* 重规划。
- 对 A* 原始路径进行 `shortcut -> resample -> gradient smoothing -> collision check -> center diff yaw` 后处理。
- 默认使用 PID 控制器跟踪路径点的 `x/y/yaw`，并保留 Pure Pursuit 作为可切换控制器。

系统整体数据流如下：

```text
Livox MID360
  -> livox_ros_driver2
  -> /livox/lidar, /livox/imu
  -> fastlio2
  -> /fastlio2/body_cloud, /fastlio2/lio_odom, TF lidar->body
  -> localizer
  -> TF map->lidar
  -> static TF body->base_link
  -> global_planner A*
  -> local_planner path follower
  -> /cmd_vel
  -> cmd_vel_bridge UDP
  -> FW-mid 底盘
```

## 2. 代码库架构

项目主目录为：

```text
FW-mid_AutoCar_ROS2_v2/src
```

主要功能包如下：

| 功能包 | 类型 | 主要职责 |
|---|---|---|
| `livox_ros_driver2` | C++ ROS2 driver | 采集 Livox MID360 点云和 IMU |
| `fastlio2` | C++ | 激光惯性里程计，输出局部里程计、body 点云、world 点云 |
| `localizer` | C++ | 基于 PCD 地图进行重定位，发布 `map -> lidar` |
| `global_planner` | Python | 读取二维地图，构建 costmap，提供 A* `GetPlan` 服务 |
| `local_planner` | Python | 路径后处理、动态障碍物检测、动态避障状态机、路径跟踪 |
| `controller` | Python | PID 控制器和 Pure Pursuit 控制器 |
| `cmd_vel_bridge` | Python | 将 `/cmd_vel` 转换为 UDP 控制命令 |
| `fw_mid_ctrl` | Python | 车机侧 CAN 控制节点，订阅控制字典并发送 CAN |
| `common_utils` | Python | 角度归一化、坐标类型、夹紧函数等通用工具 |
| `interface` | ROS2 interface | 重定位、地图保存、状态检查等自定义服务 |
| `pcd2grid` | C++/launch | PCD 到二维栅格地图的转换辅助 |

## 3. 坐标系与 TF 关系

当前关键坐标系为：

```text
map -> lidar -> body -> base_link
```

### 3.1 `map`

`map` 是二维地图和全局规划坐标系。全局 A*、RViz 目标点、路径、动态障碍物 overlay 均在 `map` 下表达。

### 3.2 `lidar`

`fastlio2` 中配置：

```yaml
world_frame: lidar
body_frame: body
```

FAST-LIO2 发布：

```text
TF: lidar -> body
```

这里的 `lidar` 更接近 FAST-LIO 的局部里程计世界系，而不是车上物理雷达外壳坐标系。

### 3.3 `body`

`body` 是 FAST-LIO 输出的运动体坐标系，与雷达/IMU 估计状态相关。FAST-LIO 输出 `/fastlio2/body_cloud`，其 frame 为 `body`。

### 3.4 `base_link`

`base_link` 是小车车体地面投影中心，是规划与控制使用的参考点。当前雷达/IMU 相对小车中心测量为：

```text
x = 0.37 m
y = 0.00 m
z = 0.78 m
pitch = +45 deg
```

由于 FAST-LIO 已经发布 `lidar -> body`，为了保持 TF 树单父节点结构，local planner launch 中发布其逆变换：

```python
arguments=[
    '0.28991', '0.0', '-0.81317',
    '0.0', '-0.785398', '0.0',
    'body', 'base_link',
]
```

也就是：

```text
body -> base_link
translation ~= (0.290, 0.0, -0.813)
rotation = pitch -45 deg
```

规划起点和控制反馈均显式使用：

```python
'robot_frame': 'base_link'
'planning_frame': 'base_link'
```

## 4. 话题、服务与节点通讯结构

### 4.1 感知与定位链路

```text
livox_ros_driver2_node
  pub /livox/lidar       livox_ros_driver2/msg/CustomMsg
  pub /livox/imu         sensor_msgs/Imu

fastlio2/lio_node
  sub /livox/lidar
  sub /livox/imu
  pub /fastlio2/body_cloud   sensor_msgs/PointCloud2
  pub /fastlio2/world_cloud  sensor_msgs/PointCloud2
  pub /fastlio2/lio_odom     nav_msgs/Odometry
  pub /fastlio2/lio_path     nav_msgs/Path
  tf  lidar -> body

localizer/localizer_node
  sub /fastlio2/body_cloud
  sub /fastlio2/lio_odom
  srv /relocalize
  srv /relocalize_check
  pub /localizer_node/map_cloud
  tf  map -> lidar
```

### 4.2 规划与控制链路

```text
global_planner/astar_planner_node
  sub /local_planner/dynamic_obstacle_points
  srv /astar_planner_node/get_plan
  pub /astar_planner_node/map
  pub /astar_planner_node/costmap
  pub /astar_planner_node/visual_plan
  pub /astar_planner_node/forbidden_zones

local_planner/path_follower_node
  sub /goal_pose
  sub /astar_planner_node/costmap
  sub /astar_planner_node/map
  sub /fastlio2/body_cloud
  client /astar_planner_node/get_plan
  pub /local_planner/global_plan
  pub /local_planner/dynamic_obstacle_points
  pub /dynamic_obstacles_markers
  pub /cmd_vel
```

### 4.3 底盘通讯链路

```text
cmd_vel_bridge/udp_sender_node
  sub /cmd_vel
  UDP -> vehicle_ip:vehicle_port

fw_mid_ctrl/can_driver_node
  sub /fw_mid/command_dict
  pub /fw_mid/feedback/velocity
  pub /fw_mid/feedback/bms
  CAN -> FW-mid chassis
```

## 5. `fastlio2` 实现逻辑

入口文件：

```text
src/fastlio2/src/lio_node.cpp
```

节点名：

```cpp
LIONode() : Node("lio_node")
```

配置文件：

```text
src/fastlio2/config/lio.yaml
```

关键参数：

```yaml
imu_topic: /livox/imu
lidar_topic: /livox/lidar
body_frame: body
world_frame: lidar
gravity_align: true
esti_il: false
```

主要流程：

1. 读取 YAML 配置。
2. 订阅 Livox 点云和 IMU。
3. 将 Livox CustomMsg 转为 PCL 点云。
4. 将点云和 IMU 放入 buffer。
5. 同步一帧点云周期内的 IMU。
6. 调用 `MapBuilder` 进行状态估计。
7. 发布 odometry、body 点云、world 点云、路径和 TF。

核心伪代码：

```cpp
on lidarCB(msg):
    cloud = livox2PCL(msg)
    lidar_buffer.push(cloud)
    sync imu_buffer and lidar_buffer
    builder.process(package)
    publish TF(lidar -> body)
    publish /fastlio2/lio_odom
    body_cloud = transform raw cloud by r_il, t_il
    publish /fastlio2/body_cloud in body frame
    world_cloud = transform raw cloud into world/lidar frame
    publish /fastlio2/world_cloud
```

## 6. `localizer` 实现逻辑

入口文件：

```text
src/localizer/src/localizer_node.cpp
```

节点订阅：

```text
cloud_topic: /fastlio2/body_cloud
odom_topic: /fastlio2/lio_odom
```

配置文件：

```text
src/localizer/config/localizer.yaml
```

重定位服务：

```text
/relocalize interface/srv/Relocalize
```

服务字段：

```text
string pcd_path
float32 x
float32 y
float32 z
float32 yaw
float32 pitch
float32 roll
---
bool success
string message
```

主要逻辑：

1. 启动节点后等待 `/relocalize` 服务调用。
2. 服务中加载 PCD 地图。
3. 根据用户给定的初始 `x,y,z,yaw,pitch,roll` 构造初值。
4. 订阅 FAST-LIO 当前 body cloud 和 lio odom。
5. 使用 ICP 将当前扫描与全局 PCD 地图匹配。
6. 计算 `map -> lidar` 偏移。
7. 按 `update_hz` 发布 TF。

重定位伪代码：

```cpp
on /relocalize(request):
    if not exists(request.pcd_path):
        return failed
    loadMap(request.pcd_path)
    initial_guess = pose(x, y, z, yaw, pitch, roll)
    service_received = true
    localize_success = false
```

TF 更新伪代码：

```cpp
on synchronized(body_cloud, lio_odom):
    current_local_pose = odom pose in lidar frame
    if service_received:
        icp_result = align(body_cloud, map, initial_guess)
        last_offset = map_body * inverse(local_body)
    publish TF map -> lidar
```

## 7. `global_planner` 实现逻辑

入口文件：

```text
src/global_planner/global_planner/astar_planner_node.py
```

launch：

```text
src/global_planner/launch/global_planner.launch.py
```

主要职责：

- 读取二维栅格地图 `map_2d.yaml`。
- 根据车体尺寸膨胀静态障碍物。
- 接收动态障碍物点并叠加到动态 costmap。
- 提供 `/astar_planner_node/get_plan` 服务。
- 发布地图、代价地图、可视化路径。

### 7.1 静态 costmap

地图来自：

```python
map_yaml = .../global_planner/maps/underground/map_2d.yaml
```

机器人尺寸：

```python
robot_length_m = 0.68
robot_width_m = 0.55
```

静态障碍膨胀半径约为车体外接圆半径：

```text
r = sqrt((length/2)^2 + (width/2)^2)
  = sqrt(0.34^2 + 0.275^2)
  ~= 0.437 m
```

### 7.2 动态障碍物 overlay

接收：

```text
/local_planner/dynamic_obstacle_points geometry_msgs/PoseArray
```

叠加逻辑：

```python
radius_px = ceil(dynamic_inflation_radius / resolution)
for wx, wy in dynamic_points_map:
    gx, gy = world_to_grid(wx, wy)
    cv2.circle(working_costmap, (gx, gy), radius_px, 100, thickness=-1)
```

当前参数：

```python
dynamic_inflation_radius = 0.5
dynamic_overlay_timeout = 2.0
```

含义：

- 动态障碍点在地图上以 0.5 m 半径进行圆形包络。
- 超过 2 秒没有刷新时，动态 overlay 过期清空。

### 7.3 A* 服务

服务：

```text
/astar_planner_node/get_plan nav_msgs/srv/GetPlan
```

输入：

```text
start: PoseStamped
goal: PoseStamped
tolerance
```

输出：

```text
plan: nav_msgs/Path
```

A* 核心逻辑：

```python
def plan_cb(request):
    start_g = world_to_grid(request.start.x, request.start.y)
    goal_g = world_to_grid(request.goal.x, request.goal.y)

    costmap = build_working_costmap()
    path_grid = a_star(start_g, goal_g, costmap)

    sampled = path_grid[::step_size]
    return Path(sampled)
```

邻居扩展时会拒绝高代价值单元：

```python
if costmap[ny, nx] > 50:
    continue
```

因此动态 overlay 值 100 会被视为不可通行。

## 8. `local_planner` 总体实现逻辑

入口文件：

```text
src/local_planner/local_planner/path_follower_node.py
```

launch：

```text
src/local_planner/launch/local_planner.launch.py
```

当前 local planner 包含四个核心模块：

| 文件 | 职责 |
|---|---|
| `path_follower_node.py` | 主状态机、目标点处理、A* 请求、路径跟踪、动态避障协调 |
| `dynamic_obstacle_layer.py` | 点云变换、裁剪、地面过滤、动态点检测、急停判断、marker 发布 |
| `path_processing.py` | 路径 shortcut、重采样、梯度平滑、碰撞检查、中心差分 yaw |
| `local_avoidance_planner.py` | 早期局部绕行方案，目前主流程已转向动态 A* 重规划 |

## 9. `path_follower_node.py` 实现逻辑

### 9.1 参数与状态

关键 frame：

```python
global_frame = 'map'
robot_frame = 'base_link'
planning_frame = 'base_link'
```

关键话题和服务：

```python
cmd_vel_topic = '/cmd_vel'
plan_topic = '/local_planner/global_plan'
planner_service = '/astar_planner_node/get_plan'
costmap_topic = '/astar_planner_node/costmap'
static_map_topic = '/astar_planner_node/map'
```

路径跟踪控制器：

```python
tracking_controller = 'pid'
```

动态避障模式：

```python
dynamic_avoidance_mode = 'astar_replan'
```

状态机状态：

```text
normal    正常跟踪全局路径
avoiding  正在执行动态 A* 避障路径
wait      障碍过近或等待可行路径
```

### 9.2 Goal 接收流程

RViz `2D Goal Pose` 发布：

```text
/goal_pose geometry_msgs/PoseStamped
```

处理逻辑：

```python
def goal_cb(msg):
    robot_pose = get_robot_pose()  # map -> base_link
    goal_pose = msg
    global_path = []
    avoidance_state = 'normal'
    clear_dynamic_history()
    publish_stop()
    reset_controllers()
    request_plan(robot_pose, kind='normal')
```

### 9.3 A* 请求起点

当前规划起点明确使用 `planning_frame=base_link`：

```python
planning_pose = get_planning_pose(robot_pose)
start.pose.position.x = planning_pose[0]
start.pose.position.y = planning_pose[1]
```

这样可以避免路径从雷达/IMU 的 `body` 点开始，而是从车体中心 `base_link` 开始。

### 9.4 A* 返回路径后的后处理

A* 返回的路径只包含原始 `x,y`，local planner 中执行：

```python
raw_points = poses_to_xy(res.plan)
global_path = process_planned_path(raw_points)
publish_path_points(global_path)
```

`global_path` 类型从原来的：

```python
List[(x, y)]
```

升级为：

```python
List[PathPoint(x, y, yaw)]
```

## 10. 路径后处理实现逻辑

文件：

```text
src/local_planner/local_planner/path_processing.py
```

### 10.1 数据结构

```python
@dataclass
class PathPoint:
    x: float
    y: float
    yaw: float = 0.0
```

### 10.2 总流程

```python
def process_path(raw_points):
    points = raw_points

    if enable_shortcut and costmap_ready:
        points = shortcut_path(points)

    points = resample_path(points, ds)

    if enable_smoothing and costmap_ready:
        points = smooth_path_gradient(points)
        points = resample_path(points, ds)

    return compute_center_diff_yaw(points)
```

注意：shortcut 和 smoothing 只有在有 costmap 碰撞检查函数时才执行，避免没有障碍检查时将路径拉穿障碍。

### 10.3 Shortcut

目的：删除不必要折线点。

伪代码：

```python
result = [path[0]]
i = 0
while i < len(path) - 1:
    j = farthest_possible_index
    while j > i + 1:
        if segment_collision_free(path[i], path[j]):
            break
        j -= 1
    result.append(path[j])
    i = j
```

碰撞检查方法：

```python
for point in samples_between(a, b, step):
    if is_occupied(point.x, point.y):
        return False
return True
```

### 10.4 Resample

目的：让路径点间距均匀，减少 lookahead 目标跳变。

当前默认：

```python
path_resample_ds = 0.10
```

伪代码：

```python
for segment p_i -> p_{i+1}:
    every ds meters:
        add interpolated point
```

### 10.5 Gradient smoothing

目的：平滑路径，同时保持不偏离原路径太多。

更新公式：

```text
p_i += w_data   * (p_original_i - p_i)
p_i += w_smooth * (p_{i-1} + p_{i+1} - 2p_i)
```

当前参数：

```python
path_smooth_weight_data = 0.20
path_smooth_weight_smooth = 0.35
path_smooth_max_iter = 80
path_smooth_tolerance = 1e-4
```

每次更新候选点时检查：

```python
segment_collision_free(prev, candidate)
segment_collision_free(candidate, next)
```

最终还会执行整条路径碰撞检查：

```python
if not path_collision_free(smoothed):
    return original_points
```

### 10.6 Center diff yaw

平滑完成后再计算 yaw：

```python
if i == 0:
    yaw = atan2(y1 - y0, x1 - x0)
elif i == last:
    yaw = atan2(y_last - y_prev, x_last - x_prev)
else:
    yaw = atan2(y[i+1] - y[i-1], x[i+1] - x[i-1])
```

这一顺序很关键：

```text
先优化 x/y，再从最终 x/y 几何形状计算 yaw。
```

## 11. 动态障碍物检测与避障逻辑

文件：

```text
src/local_planner/local_planner/dynamic_obstacle_layer.py
```

### 11.1 点云输入与坐标转换

订阅：

```text
/fastlio2/body_cloud
```

由于控制和规划在 `base_link` 下进行，动态层会将点云从 `body` 转换到 `base_link`：

```python
lookup_transform(robot_frame, cloud_frame, Time())
transform_point(x, y, z, transform)
```

### 11.2 点云裁剪与过滤

当前参数：

```python
dynamic_x_min = -0.3
dynamic_x_max = 3.0
dynamic_y_abs = 1.5
dynamic_z_min = -0.3
dynamic_z_max = 1.0
dynamic_ground_filter_enabled = True
dynamic_ground_z_max = 0.08
```

含义：

- 只保留车体附近前后范围内点。
- 地面过滤后，低于 `z=0.08m` 的点被忽略。
- 点云先按 `dynamic_point_step` 降采样，再限制到 `dynamic_max_points`。

### 11.3 当前帧动态障碍物 marker

发布：

```text
/dynamic_obstacles_markers visualization_msgs/MarkerArray
```

用于 RViz 查看当前检测到的动态障碍物点和中心点。

### 11.4 急停策略

当前急停模式：

```python
emergency_stop_mode = 'center_envelope'
dynamic_center_stop_radius = 0.45
```

逻辑：

```python
if x >= emergency_x_min and x*x + y*y <= center_stop_radius^2:
    emergency_stop = True
```

其含义是：只有障碍物包络接近 `base_link` 参考点时才急停，避免车前矩形角落扫到旁侧障碍物而误停。

### 11.5 进入动态 A* 避障

在 `path_follower_node.py` 中，检测区域为：

```python
dynamic_detect_x_min = 0.0
dynamic_detect_x_max = 2.0
dynamic_detect_y_abs = 0.7
dynamic_min_obstacle_points = 5
dynamic_confirm_frames = 3
```

前方障碍物判断：

```python
for local point lx, ly:
    if lx <= x_min: continue
    if lx > x_max: continue
    if abs(ly) > y_abs: continue
    if point belongs to static map: continue
    keep point

largest_cluster = cluster(front_points)
if len(largest_cluster) >= min_points:
    has_obs = True
```

连续稳定检测 `dynamic_confirm_frames` 帧后，才进入动态避障。

### 11.6 动态障碍物历史与 overlay

检测到障碍物后，local planner 将障碍物点从车体系转换到 map 系，存入历史窗口：

```python
dynamic_history_window_sec = 3.0
```

发布：

```text
/local_planner/dynamic_obstacle_points geometry_msgs/PoseArray
```

global planner 订阅该话题，将动态点以 `dynamic_inflation_radius=0.5m` 叠加到 costmap。

### 11.7 动态重规划过程

状态机伪代码：

```python
if emergency_stop:
    state = 'wait'
    publish_stop()

elif has_obs and obs_min_x <= dynamic_stop_distance:
    state = 'wait'
    publish_stop()

elif confirmed_has_obs and obs_min_x > dynamic_stop_distance:
    state = 'avoiding'
    publish_dynamic_obstacle_overlay()
    request_plan(kind='avoidance')
    if keep_moving_during_replan:
        keep following old path slowly
    else:
        publish_stop()

elif state in ['avoiding', 'wait'] and should_exit_avoidance():
    clear_dynamic_history()
    request_plan(kind='normal')
```

为了减少重规划卡顿，当前启用：

```python
dynamic_keep_moving_during_replan = True
dynamic_replan_slow_vx_limit = 0.08
dynamic_replan_slow_wz_limit = 0.12
```

## 12. 控制器实现逻辑

控制器包：

```text
src/controller/controller
```

当前包含：

```text
pid_controller.py
pure_pursuit_controller.py
```

### 12.1 PIDPathController

PID 控制器是当前默认控制器：

```python
tracking_controller = 'pid'
```

由于 FW-mid 当前固定使用 4T4D `vx + wz` 模式，控制器不能用 `vy` 直接跟踪横向误差。因此当前 PID 控制采用如下分解：

```text
x_body 误差 -> vx
y_body 误差 -> wz 修正
路径 yaw 误差 -> wz 修正
vy = 0
```

PID 控制器逻辑：

1. 选取 lookahead target。
2. 将 target 从 map 转换到车体坐标系。
3. 使用 `x_body` 构造前向误差，控制 `vx`。
4. 使用 `y_body` 构造横向角误差。
5. 使用路径点 `target.yaw` 构造航向误差。
6. 将横向误差和航向误差组合为 `yaw_error`，通过 PID 控制 `wz`。
7. `vy=0`。

核心公式：

```python
x_body = cos(yaw)*dx + sin(yaw)*dy
y_body = -sin(yaw)*dx + cos(yaw)*dy

lateral_error = atan2(y_body, max(0.05, x_body))
heading_error = normalize(target.yaw - robot_yaw)
yaw_error = heading_error + pid_kp_lateral * lateral_error

wz = kp*yaw_error + ki*integral + kd*derivative
vx = kp_x*x_body + ki_x*integral_x + kd_x*derivative_x
```

大角度转向时会降速：

```python
if abs(yaw_error) > stop_rotate_yaw:
    vx = 0
else:
    vx *= yaw_scale
```

### 12.2 PurePursuitController

Pure Pursuit 当前作为可选控制器保留。若需要切换，可在 launch 中设置：

```python
tracking_controller = 'pure_pursuit'
```

输入：

```python
robot_pose = (rx, ry, yaw)
path = List[PathPoint(x, y, yaw)]
target = lookahead PathPoint
```

核心计算：

```python
dx = target.x - rx
dy = target.y - ry

x_body = cos(yaw)*dx + sin(yaw)*dy
y_body = -sin(yaw)*dx + cos(yaw)*dy

Ld^2 = x_body^2 + y_body^2
curvature = 2*y_body / Ld^2
heading_error = normalize(target.yaw - yaw)
```

速度：

```python
vx = pp_k_v * max(0, x_body)
vx = clamp(vx, 0, pp_max_vx)
vx *= goal_approach_scale
vx *= curvature_scale
```

角速度：

```python
wz = vx * curvature + pp_heading_gain * heading_error
wz = clamp(wz, -pp_max_wz, pp_max_wz)
```

最终：

```python
return vx, 0.0, wz
```

### 12.3 限加速度

Pure Pursuit 和 PID 都包含限加速度逻辑：

```python
delta = accel_limit * dt
cmd = clamp(target_cmd, previous_cmd - delta, previous_cmd + delta)
```

这可以减少起步、转弯和路径切换时的速度突变。

## 13. `/cmd_vel` 到底盘下发

文件：

```text
src/cmd_vel_bridge/cmd_vel_bridge/udp_sender_node.py
```

订阅：

```text
/cmd_vel geometry_msgs/Twist
```

参数：

```python
target_ip = '192.168.93.55'
target_port = 9999
drive_gear = 6
zero_gear = 6
max_vx = 0.5
max_vy = 0.0
max_wz_rad = 0.8
```

节点将 ROS2 Twist 转换成 UDP 控制字典，发送到车机端。车机端 `fw_mid_ctrl` 再将控制字典转换为 CAN 命令。

## 14. 当前运行步骤

推荐启动顺序：

```text
1. livox_ros_driver2
2. fastlio2
3. localizer
4. /relocalize 加载 PCD 地图
5. global_planner
6. local_planner
7. cmd_vel_bridge
8. RViz 2D Goal Pose
```

核心命令：

```bash
cd ~/moyu_proj/FW-mid_AutoCar_ROS/FW-mid_AutoCar_ROS2_v2
colcon build
source install/setup.bash
```

启动 Livox：

```bash
ros2 launch livox_ros_driver2 rviz_MID360_launch.py
```

启动 FAST-LIO2：

```bash
ros2 run fastlio2 lio_node --ros-args \
  -p config_path:=$(pwd)/src/fastlio2/config/lio.yaml
```

启动 localizer：

```bash
ros2 run localizer localizer_node --ros-args \
  -p config_path:=$(pwd)/src/localizer/config/localizer.yaml
```

重定位：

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

启动全局规划：

```bash
ros2 launch global_planner global_planner.launch.py
```

启动局部规划：

```bash
ros2 launch local_planner local_planner.launch.py
```

启动速度桥：

```bash
ros2 launch cmd_vel_bridge cmd_vel_bridge.launch.py
```

## 15. 关键调试话题

```bash
ros2 topic hz /livox/lidar
ros2 topic hz /livox/imu
ros2 topic hz /fastlio2/body_cloud
ros2 topic echo /cmd_vel
ros2 topic echo /local_planner/global_plan
ros2 topic echo /local_planner/dynamic_obstacle_points
ros2 run tf2_ros tf2_echo map base_link
ros2 run tf2_ros tf2_echo body base_link
```

RViz 中重点显示：

- `/astar_planner_node/map`
- `/astar_planner_node/costmap`
- `/astar_planner_node/visual_plan`
- `/local_planner/global_plan`
- `/local_planner/dynamic_obstacle_points`
- `/dynamic_obstacles_markers`
- TF tree

## 16. 代码当前特点与后续优化方向

当前项目已经具备：

- `base_link` 作为统一规划和控制参考点。
- 动态障碍物点云检测、地面过滤、坐标转换和 marker 可视化。
- 动态障碍物历史窗口与全局 costmap overlay。
- A* 原始路径后处理。
- PID `x/y/yaw` 路径跟踪，并保留 Pure Pursuit 可切换方案。
- 4T4D `vx + wz` 控制输出。
- 动态重规划时低速继续跟踪，减少急停。

后续可以继续优化：

1. 将动态障碍物包络从点级圆形叠加升级为聚类轮廓或椭圆包络。
2. 在 local planner 增加短时轨迹碰撞预测，而不只依赖 global costmap。
3. 将路径平滑参数按静态路径和动态避障路径分开配置。
4. 对 PID 控制引入动态 lookahead 或分段目标点选择：

```text
Ld = Ld_min + k * vx
```

5. 为移动障碍物引入速度估计和预测占据区域。
