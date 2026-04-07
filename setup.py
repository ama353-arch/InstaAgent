from setuptools import setup, find_packages
from pathlib import Path

# Read the long description from README.md
long_description = (Path(__file__).parent / "README.md").read_text(encoding="utf-8")

# Read pinned requirements from requirements.txt
requirements = [
    line.strip()
    for line in (Path(__file__).parent / "requirements.txt").read_text(encoding="utf-8").splitlines()
    if line.strip() and not line.startswith("#")
]

setup(
    name="instaagent",
    version="0.1.0",
    author="InstaAgent Contributors",
    description="macOS menu bar app that downloads Instagram content, analyzes it with AI, and organizes it into smart folders.",
    long_description=long_description,
    long_description_content_type="text/markdown",
    url="https://github.com/instaagent/instaagent",
    license="MIT",
    packages=find_packages(exclude=["tests", "tests.*"]),
    python_requires=">=3.9",
    install_requires=requirements,
    entry_points={
        "console_scripts": [
            "instaagent=instaagent.app:main",
        ],
    },
    classifiers=[
        "Development Status :: 3 - Alpha",
        "Intended Audience :: End Users/Desktop",
        "License :: OSI Approved :: MIT License",
        "Operating System :: MacOS",
        "Programming Language :: Python :: 3",
        "Programming Language :: Python :: 3.9",
        "Programming Language :: Python :: 3.10",
        "Programming Language :: Python :: 3.11",
        "Programming Language :: Python :: 3.12",
        "Topic :: Multimedia",
        "Topic :: Internet",
    ],
    include_package_data=True,
    package_data={
        "instaagent": ["templates/*.html", "static/**/*"],
    },
)
