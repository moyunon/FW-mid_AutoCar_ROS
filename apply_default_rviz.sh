#!/usr/bin/env bash
set -euo pipefail

# Apply a default RViz2 configuration for FW-mid_AutoCar ROS2 custom_planner.
# Run this script from the repository root: FW-mid_AutoCar_ROS

ROOT="$(pwd)"
PKG_DIR="$ROOT/FW-mid_AutoCar_ROS2_v2/src/custom_planner"

if [ ! -d "$PKG_DIR" ]; then
  echo "[ERROR] Cannot find ROS2 custom_planner package at: $PKG_DIR" >&2
  echo "        Please run this script from the repository root, e.g.:" >&2
  echo "        cd ~/moyu_proj/FW-mid_AutoCar_ROS" >&2
  echo "        bash ~/Downloads/apply_default_rviz.sh" >&2
  exit 1
fi

mkdir -p "$PKG_DIR/rviz" "$PKG_DIR/launch"

cat > "$PKG_DIR/rviz/default.rviz" <<'RVIZ'
Panels:
  - Class: rviz_common/Displays
    Help Height: 78
    Name: Displays
    Property Tree Widget:
      Expanded:
        - /Global Options1
        - /Status1
        - /Map1
        - /Costmap1
        - /Forbidden Zones1
        - /AStar Visual Plan1
        - /Local Navigator Plan1
        - /TF1
      Splitter Ratio: 0.5
    Tree Height: 720
  - Class: rviz_common/Selection
    Name: Selection
  - Class: rviz_common/Tool Properties
    Expanded:
      - /2D Goal Pose1
      - /2D Pose Estimate1
    Name: Tool Properties
    Splitter Ratio: 0.588679
  - Class: rviz_common/Views
    Expanded:
      - /Current View1
    Name: Views
Visualization Manager:
  Class: ""
  Displays:
    - Alpha: 0.5
      Cell Size: 1
      Class: rviz_default_plugins/Grid
      Color: 160; 160; 164
      Enabled: true
      Line Style:
        Line Width: 0.03
        Value: Lines
      Name: Grid
      Normal Cell Count: 0
      Offset:
        X: 0
        Y: 0
        Z: 0
      Plane: XY
      Plane Cell Count: 80
      Reference Frame: <Fixed Frame>
      Value: true
    - Alpha: 0.75
      Class: rviz_default_plugins/Map
      Color Scheme: map
      Draw Behind: true
      Enabled: true
      Name: Map
      Topic:
        Depth: 5
        Durability Policy: Volatile
        History Policy: Keep Last
        Reliability Policy: Reliable
        Value: /astar_planner_node/map
      Update Topic:
        Value: ""
      Use Timestamp: false
      Value: true
    - Alpha: 0.35
      Class: rviz_default_plugins/Map
      Color Scheme: costmap
      Draw Behind: false
      Enabled: true
      Name: Costmap
      Topic:
        Depth: 5
        Durability Policy: Volatile
        History Policy: Keep Last
        Reliability Policy: Reliable
        Value: /astar_planner_node/costmap
      Update Topic:
        Value: ""
      Use Timestamp: false
      Value: true
    - Class: rviz_default_plugins/MarkerArray
      Enabled: true
      Name: Forbidden Zones
      Namespaces:
        "": true
      Topic:
        Depth: 5
        Durability Policy: Volatile
        History Policy: Keep Last
        Reliability Policy: Reliable
        Value: /astar_planner_node/forbidden_zones
      Value: true
    - Alpha: 1
      Buffer Length: 1
      Class: rviz_default_plugins/Path
      Color: 25; 255; 0
      Enabled: true
      Head Diameter: 0.18
      Head Length: 0.25
      Length: 0.3
      Line Style: Lines
      Line Width: 0.08
      Name: AStar Visual Plan
      Offset:
        X: 0
        Y: 0
        Z: 0.05
      Pose Color: 255; 85; 255
      Pose Style: None
      Radius: 0.03
      Shaft Diameter: 0.08
      Shaft Length: 0.25
      Topic:
        Depth: 5
        Durability Policy: Volatile
        History Policy: Keep Last
        Reliability Policy: Reliable
        Value: /astar_planner_node/visual_plan
      Value: true
    - Alpha: 1
      Buffer Length: 1
      Class: rviz_default_plugins/Path
      Color: 0; 120; 255
      Enabled: true
      Head Diameter: 0.18
      Head Length: 0.25
      Length: 0.3
      Line Style: Lines
      Line Width: 0.05
      Name: Local Navigator Plan
      Offset:
        X: 0
        Y: 0
        Z: 0.1
      Pose Color: 255; 255; 0
      Pose Style: None
      Radius: 0.03
      Shaft Diameter: 0.08
      Shaft Length: 0.25
      Topic:
        Depth: 5
        Durability Policy: Volatile
        History Policy: Keep Last
        Reliability Policy: Reliable
        Value: /local_navigator/global_plan
      Value: true
    - Class: rviz_default_plugins/TF
      Enabled: true
      Frame Timeout: 15
      Frames:
        All Enabled: true
      Marker Scale: 0.6
      Name: TF
      Show Arrows: true
      Show Axes: true
      Show Names: true
      Tree:
        {}
      Update Interval: 0
      Value: true
    - Alpha: 1
      Axes Length: 0.5
      Axes Radius: 0.04
      Class: rviz_default_plugins/Pose
      Color: 255; 25; 0
      Enabled: true
      Head Length: 0.3
      Head Radius: 0.08
      Name: Goal Pose
      Shaft Length: 0.5
      Shaft Radius: 0.04
      Shape: Arrow
      Topic:
        Depth: 5
        Durability Policy: Volatile
        History Policy: Keep Last
        Reliability Policy: Reliable
        Value: /goal_pose
      Value: true
  Enabled: true
  Global Options:
    Background Color: 48; 48; 48
    Fixed Frame: map
    Frame Rate: 30
  Name: root
  Tools:
    - Class: rviz_default_plugins/Interact
      Hide Inactive Objects: true
    - Class: rviz_default_plugins/MoveCamera
    - Class: rviz_default_plugins/Select
    - Class: rviz_default_plugins/FocusCamera
    - Class: rviz_default_plugins/Measure
      Line color: 128; 128; 0
    - Class: rviz_default_plugins/SetInitialPose
      Covariance x: 0.25
      Covariance y: 0.25
      Covariance yaw: 0.06853891909122467
      Topic:
        Depth: 5
        Durability Policy: Volatile
        History Policy: Keep Last
        Reliability Policy: Reliable
        Value: /initialpose
    - Class: rviz_default_plugins/SetGoal
      Topic:
        Depth: 5
        Durability Policy: Volatile
        History Policy: Keep Last
        Reliability Policy: Reliable
        Value: /goal_pose
    - Class: rviz_default_plugins/PublishPoint
      Single click: true
      Topic:
        Depth: 5
        Durability Policy: Volatile
        History Policy: Keep Last
        Reliability Policy: Reliable
        Value: /clicked_point
  Transformation:
    Current:
      Class: rviz_default_plugins/TF
  Value: true
  Views:
    Current:
      Class: rviz_default_plugins/Orbit
      Distance: 10
      Enable Stereo Rendering:
        Stereo Eye Separation: 0.06
        Stereo Focal Distance: 1
        Swap Stereo Eyes: false
        Value: false
      Focal Point:
        X: 0
        Y: 0
        Z: 0
      Focal Shape Fixed Size: true
      Focal Shape Size: 0.05
      Invert Z Axis: false
      Name: Current View
      Near Clip Distance: 0.01
      Pitch: 0.785398
      Target Frame: <Fixed Frame>
      Value: Orbit (rviz_default_plugins)
      Yaw: 0.785398
    Saved: ~
Window Geometry:
  Displays:
    collapsed: false
  Height: 1056
  Hide Left Dock: false
  Hide Right Dock: false
  QMainWindow State: 000000ff00000000fd00000004000000000000019300000399fc0200000008fb000000100044006900730070006c006100790073010000003d00000399000000c900fffffffb0000001200530065006c0065006300740069006e000000025a000000b20000005c00fffffffb0000001e0054006f006f006c002000500072006f007000650072007400690065007300000000025a000000b20000005c00fffffffb00000012005600690065007700730001000001d300000203000000a400ffffff000000010000010f00000399fc0200000003fb0000000a00560069006500770073000000003d00000399000000a400fffffffb0000000a00540069006d00650100000000000000000000000000000000fb0000000800540069006d00650100000000000000000000000000000000000000050000039900000004000000040000000800000008fc0000000100000002000000010000000a0054006f006f006c00730100000000ffffffff0000000000000000
  Selection:
    collapsed: false
  Tool Properties:
    collapsed: false
  Views:
    collapsed: false
  Width: 1680
  X: 0
  Y: 0
RVIZ

cat > "$PKG_DIR/launch/rviz_default.launch.py" <<'PY'
#!/usr/bin/env python3

import os
from launch import LaunchDescription
from launch_ros.actions import Node
from ament_index_python.packages import get_package_share_directory


def generate_launch_description():
    rviz_config = os.path.join(
        get_package_share_directory('custom_planner'),
        'rviz',
        'default.rviz',
    )

    return LaunchDescription([
        Node(
            package='rviz2',
            executable='rviz2',
            name='rviz2',
            output='screen',
            arguments=['-d', rviz_config],
        )
    ])
PY

# Patch setup.py so rviz/*.rviz and launch/*.launch.py are installed into share/custom_planner.
SETUP_PY="$PKG_DIR/setup.py"
if [ -f "$SETUP_PY" ]; then
  python3 - <<'PY' "$SETUP_PY"
import pathlib
import re
import sys

p = pathlib.Path(sys.argv[1])
s = p.read_text()

if 'from glob import glob' not in s:
    s = 'from glob import glob\n' + s
if 'import os' not in s:
    s = 'import os\n' + s

entries = []
if "glob('launch/*.launch.py')" not in s and 'glob("launch/*.launch.py")' not in s:
    entries.append("        (os.path.join('share', package_name, 'launch'), glob('launch/*.launch.py')),")
if "glob('rviz/*.rviz')" not in s and 'glob("rviz/*.rviz")' not in s:
    entries.append("        (os.path.join('share', package_name, 'rviz'), glob('rviz/*.rviz')),")

if entries:
    # Insert after the package.xml data_files line when possible.
    pattern = r"(\s*\(os\.path\.join\('share', package_name\), \['package\.xml'\]\),\n)"
    if re.search(pattern, s):
        s = re.sub(pattern, r"\1" + "\n".join(entries) + "\n", s, count=1)
    else:
        print('[WARN] Could not auto-patch setup.py data_files. Please add these entries manually:')
        print('\n'.join(entries))

p.write_text(s)
PY
else
  echo "[WARN] setup.py not found at $SETUP_PY. If rviz_default.launch.py is not found after build, add rviz/ and launch/ to setup.py data_files manually."
fi

echo "[OK] Created: $PKG_DIR/rviz/default.rviz"
echo "[OK] Created: $PKG_DIR/launch/rviz_default.launch.py"
echo "[NEXT] Rebuild ROS2 package:"
echo "       cd $ROOT/FW-mid_AutoCar_ROS2_v2"
echo "       colcon build --packages-select custom_planner --symlink-install"
echo "       source install/setup.bash"
echo "       ros2 launch custom_planner rviz_default.launch.py"
