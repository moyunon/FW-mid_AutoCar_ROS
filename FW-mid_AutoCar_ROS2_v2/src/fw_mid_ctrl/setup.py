from glob import glob
import os
from setuptools import find_packages, setup

package_name = 'fw_mid_ctrl'

setup(
    name=package_name,
    version='0.0.0',
    packages=find_packages(exclude=['test']),
    data_files=[
        ('share/ament_index/resource_index/packages',
            ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
        (os.path.join('share', package_name, 'launch'), glob('launch/*.py')),
    ],
    install_requires=['setuptools', 'python-can'],
    zip_safe=True,
    maintainer='zaq',
    maintainer_email='2714300632@qq.com',
    description='TODO: Package description',
    license='TODO: License declaration',
    tests_require=['pytest'],
    extras_require={
        'test': [
            'pytest',
        ],
    },
    entry_points={
        'console_scripts': [
            'can_driver_node = fw_mid_ctrl.can_driver_node:main',
        ],
    },
)
