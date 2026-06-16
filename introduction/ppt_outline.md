# 课堂展示 PPT 大纲

## 第 1 页：项目标题

**标题文案**

FW-mid AutoCar ROS2 自动导航系统设计与实现

**副标题**

基于 Livox MID360、FAST-LIO2、A*、动态障碍物检测与 PID 路径跟踪控制

**页面要点**

- 项目目标：实现小车定位、规划、动态避障与路径跟踪闭环
- 当前重点：4T4D 模式下固定使用 `vx + wz`
- 展示内容：系统架构、代码实现、动态避障、路径优化、实车调试

**建议图片**

- 实车照片一张，最好是小车带 MID360 的侧前方照片
- 右下角可放项目 ROS2 logo 或简化系统图

---

## 第 2 页：项目背景与任务目标

**标题文案**

项目背景与任务目标

**正文文案**

- 面向 FW-mid 小车构建完整自动导航链路
- 利用 MID360 点云与 IMU 实现实时定位
- 基于二维栅格地图进行全局 A* 路径规划
- 针对临时静止障碍物实现动态避障
- 控制模式固定为 4T4D：只输出 `vx + wz`，不使用横移

**建议图片**

- 实验场地照片
- 小车车体坐标系示意图：`base_link` 在车体地面中心，雷达在前上方

---

## 第 3 页：系统总体架构

**标题文案**

ROS2 系统总体架构

**正文文案**

```text
MID360
→ livox_ros_driver2
→ fastlio2
→ localizer
→ global_planner
→ local_planner
→ cmd_vel_bridge
→ FW-mid chassis
```

**讲解重点**

- 感知层：Livox 点云与 IMU
- 定位层：FAST-LIO2 + ICP 重定位
- 规划层：A* + 动态障碍物 overlay
- 控制层：路径后处理 + PID x/y/yaw 跟踪
- 执行层：`/cmd_vel` 通过 UDP/CAN 下发

**建议图片**

- 系统架构框图，建议用横向流程图
- 每个功能包用不同颜色表示

---

## 第 4 页：代码库结构

**标题文案**

功能包划分与代码库结构

**正文文案**

| 功能包 | 作用 |
|---|---|
| `fastlio2` | 激光惯性里程计 |
| `localizer` | PCD 地图重定位 |
| `global_planner` | A* 全局路径规划 |
| `local_planner` | 动态避障、路径后处理、路径跟踪 |
| `controller` | PID 与 Pure Pursuit 控制器 |
| `cmd_vel_bridge` | `/cmd_vel` UDP 下发 |

**建议图片**

- VS Code 工程目录截图
- 或者用树状图展示 `src/` 下主要功能包

---

## 第 5 页：坐标系设计

**标题文案**

坐标系与 TF 关系

**正文文案**

当前 TF 链：

```text
map -> lidar -> body -> base_link
```

- `map`：全局地图坐标系
- `lidar`：FAST-LIO 局部世界系
- `body`：FAST-LIO 运动体坐标系
- `base_link`：小车车体地面投影中心

**关键说明**

- 规划起点和控制反馈使用 `base_link`
- 点云从 `body` 转换到 `base_link` 后用于动态障碍检测

**建议图片**

- RViz 中 TF 显示截图
- 自绘坐标系图：雷达在车体前方 0.37m、高 0.78m、下俯 45 度

---

## 第 6 页：定位链路

**标题文案**

FAST-LIO2 与 PCD 地图重定位

**正文文案**

FAST-LIO2 输出：

```text
/fastlio2/body_cloud
/fastlio2/world_cloud
/fastlio2/lio_odom
TF: lidar -> body
```

localizer 功能：

- 加载 PCD 地图
- 使用 ICP 与当前点云匹配
- 发布 `map -> lidar`

**伪代码**

```cpp
cloud + odom -> ICP(map)
offset = map_body * inverse(lidar_body)
publish TF(map -> lidar)
```

**建议图片**

- `/fastlio2/world_cloud` 或 `/fastlio2/body_cloud` RViz 截图
- PCD 地图点云截图

---

## 第 7 页：全局规划器

**标题文案**

A* 全局规划与代价地图构建

**正文文案**

全局规划器输入：

- 2D 栅格地图 `map_2d.yaml`
- 起点 `base_link`
- RViz 目标点 `/goal_pose`
- 动态障碍物点 `/local_planner/dynamic_obstacle_points`

输出：

- `/astar_planner_node/map`
- `/astar_planner_node/costmap`
- `/astar_planner_node/visual_plan`
- `/astar_planner_node/get_plan`

**伪代码**

```python
costmap = static_map_inflation()
costmap += dynamic_overlay()
path = AStar(start, goal, costmap)
```

**建议图片**

- RViz 中二维地图和 A* 路径截图
- costmap 可视化截图

---

## 第 8 页：动态障碍物检测

**标题文案**

动态障碍物点云检测与过滤

**正文文案**

输入：

```text
/fastlio2/body_cloud
```

处理流程：

```text
body 点云
→ TF 转到 base_link
→ x/y/z 裁剪
→ 地面过滤
→ 点云降采样
→ 聚类
→ 当前帧 marker
```

关键参数：

```text
dynamic_x_max = 3.0
dynamic_y_abs = 1.5
dynamic_ground_z_max = 0.08
```

**建议图片**

- RViz 中动态障碍物 marker 截图
- 点云过滤前后对比图

---

## 第 9 页：动态避障状态机

**标题文案**

动态障碍物避障状态机

**正文文案**

状态：

```text
normal -> avoiding -> wait -> normal
```

触发条件：

- 前方检测到稳定障碍物
- 障碍物距离大于急停距离时触发动态 A*
- 障碍物过近时进入 wait 并停车
- 障碍物到车后方并扫描清空后退出避障

**伪代码**

```python
if emergency_stop:
    stop()
elif confirmed_obstacle:
    publish_dynamic_overlay()
    request_astar_replan()
elif obstacle_behind_and_clear:
    clear_overlay()
    request_static_replan()
```

**建议图片**

- 状态机图
- 遇障重规划路径 RViz 截图

---

## 第 10 页：动态障碍物包络

**标题文案**

动态障碍物如何进入代价地图

**正文文案**

local planner 发布：

```text
/local_planner/dynamic_obstacle_points
```

global planner 叠加：

```python
cv2.circle(costmap, obstacle_grid, radius_px, 100)
```

当前包络：

```text
dynamic_inflation_radius = 0.5 m
```

规划器拒绝：

```python
if costmap[y, x] > 50:
    continue
```

**建议图片**

- 粉色动态障碍物包络截图
- 点云、marker、costmap 三者叠加截图

---

## 第 11 页：路径后处理算法

**标题文案**

A* 路径后处理：从折线到可跟踪路径

**正文文案**

路径处理流程：

```text
A* 原始 x/y
→ shortcut
→ resample
→ gradient smoothing
→ collision check
→ center diff yaw
```

作用：

- 删除多余折线
- 统一路径点间距
- 平滑折角
- 生成路径点 yaw
- 降低控制器目标点跳变

**建议图片**

- 原始 A* 路径与平滑后路径对比图
- 代码截图：`process_path()`

---

## 第 12 页：路径平滑实现

**标题文案**

Shortcut 与 Gradient Smoothing 实现逻辑

**正文文案**

Shortcut：

```python
if segment_collision_free(Pi, Pj):
    remove middle points
```

Gradient smoothing：

```text
p_i += w_data * (p_original - p_i)
p_i += w_smooth * (p_{i-1}+p_{i+1}-2p_i)
```

碰撞保护：

```python
if smoothed_path_collision:
    return original_path
```

**建议图片**

- 三段式路径平滑示意图
- 代码截图：`shortcut_path()` 和 `smooth_path_gradient()`

---

## 第 13 页：PID 路径跟踪控制器

**标题文案**

4T4D 模式下的 PID x/y/yaw 跟踪

**正文文案**

控制输出：

```text
vx + wz
vy = 0
```

控制思想：

```text
x_body 误差 -> vx
y_body 误差 -> wz
路径 yaw 误差 -> wz
```

核心公式：

```text
lateral_error = atan2(y_body, x_body)
heading_error = target_yaw - robot_yaw
yaw_error = heading_error + k_lateral * lateral_error
wz = PID(yaw_error)
vx = PID(x_body)
```

控制特点：

- 不使用横移 `vy`
- 横向误差通过车体转向修正
- 路径点 yaw 来自中心差分
- 含限加速度，减少速度突变

**建议图片**

- PID 控制框图：`x_body -> vx`，`y_body + yaw_error -> wz`
- 代码截图：`pid_controller.py`

---

## 第 14 页：实车运行流程

**标题文案**

实车启动流程

**正文文案**

启动顺序：

```text
1. Livox driver
2. FAST-LIO2
3. localizer
4. /relocalize
5. global_planner
6. local_planner
7. cmd_vel_bridge
8. RViz 2D Goal Pose
```

常用检查：

```bash
ros2 topic hz /fastlio2/body_cloud
ros2 run tf2_ros tf2_echo map base_link
ros2 topic echo /cmd_vel
```

**建议图片**

- 终端多窗口运行截图
- RViz 全局界面截图

---

## 第 15 页：调试问题与解决方案

**标题文案**

关键调试问题与工程修正

**正文文案**

问题 1：雷达看到了大量地面点  
解决：建立 `base_link`，将点云转到车体水平坐标系，降低 `dynamic_ground_z_max`

问题 2：规划起点偏向 body  
解决：新增 `planning_frame=base_link`

问题 3：急停矩形角落误触发  
解决：改为 `center_envelope`，以 `base_link` 点进入包络为急停条件

问题 4：路径变向顿挫  
解决：路径后处理 + PID x/y/yaw 跟踪 + 限加速度

**建议图片**

- 问题前后对比 RViz 截图
- TF 修正前后截图

---

## 第 16 页：当前成果展示

**标题文案**

当前成果

**正文文案**

已实现：

- 基于 `base_link` 的统一规划与控制
- 动态障碍物检测与全局 costmap overlay
- 动态 A* 重规划
- A* 路径后处理
- PID x/y/yaw 路径跟踪
- 4T4D `vx + wz` 输出
- RViz 动态障碍物可视化

**建议图片**

- 实机运行照片
- RViz 中路径、障碍物、costmap、TF 同屏截图

---

## 第 17 页：不足与后续优化

**标题文案**

后续优化方向

**正文文案**

后续计划：

- 动态障碍物由点包络升级为聚类轮廓包络
- 增加局部短时轨迹碰撞预测
- 使用动态 lookahead：

```text
Ld = Ld_min + k * vx
```

- 针对移动障碍物估计速度并预测占据区域
- 对路径平滑参数区分普通路径和避障路径

**建议图片**

- 未来路线图
- 行人横穿场景示意图

---

## 第 18 页：总结

**标题文案**

总结

**正文文案**

本项目完成了从感知、定位、规划、避障到控制下发的 ROS2 自动导航闭环。当前系统以 `base_link` 作为车体统一参考点，通过全局 A* 与动态障碍物 overlay 实现临时障碍物绕行，并通过路径后处理和 PID x/y/yaw 跟踪控制提升了 4T4D 模式下的路径跟踪稳定性。

**建议图片**

- 一张完整系统闭环图
- 或者实车在 RViz 路径引导下运行的照片
