import os
from glob import glob
from setuptools import find_packages, setup

package_name = 'global_planner'

setup(
    name=package_name,
    version='0.0.0',
    packages=find_packages(exclude=['test']),
    data_files=[
        ('share/ament_index/resource_index/packages', ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
        (os.path.join('share', package_name, 'maps', 'underground'), glob('maps/underground/*')),
        (os.path.join('share', package_name, 'launch'), glob('launch/*.py')),
        (os.path.join('share', package_name, 'rviz'), glob('rviz/*.rviz')),
    ],
    install_requires=['setuptools', 'opencv-python', 'pyyaml', 'numpy'],
    zip_safe=True,
    maintainer='zaq',
    maintainer_email='2714300632@qq.com',
    description='A* global path planner.',
    license='MIT',
    entry_points={
        'console_scripts': [
            'astar_planner_node = global_planner.astar_planner_node:main',
        ],
    },
)
