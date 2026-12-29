# Installation & Setup Guide

Get the DC Fabric Builder running on your machine in under 2 minutes.

---

## Requirements

- **Python 3.6 or higher** (already installed on Mac and most Linux)
- **A web browser** (Chrome, Firefox, Safari, Edge)
- No admin/root access needed

### Check if Python is installed

Open your terminal and run:

```bash
python3 --version
```

You should see something like `Python 3.9.6` or higher. If you get "command not found":

| OS | How to install Python |
|----|-----------------------|
| **Mac** | `brew install python3` or download from [python.org/downloads](https://www.python.org/downloads/) |
| **Windows** | Download from [python.org/downloads](https://www.python.org/downloads/) — check "Add to PATH" during install |
| **Ubuntu/Debian** | `sudo apt install python3` |
| **CentOS/RHEL** | `sudo yum install python3` |

---

## Installation

### Option 1: Clone from GitHub (recommended)

```bash
git clone https://github.com/vermanutan/dc-fabric-builder.git
cd dc-fabric-builder
```

### Option 2: Download ZIP (no Git needed)

1. Go to [https://github.com/vermanutan/dc-fabric-builder](https://github.com/vermanutan/dc-fabric-builder)
2. Click the green **Code** button → **Download ZIP**
3. Extract the ZIP file
4. Open terminal and `cd` into the extracted folder:

```bash
cd ~/Downloads/dc-fabric-builder-main
```

---

## Running the Tool

### Start the Web GUI

```bash
python3 app.py
```

Your browser opens automatically to `http://localhost:8080`. If it doesn't, open the URL manually.

To stop the server, press **Ctrl+C** in the terminal.

### Start the CLI Wizard (alternative — no browser needed)

```bash
python3 dc_fabric_builder.py
```

Follow the 6-step prompts in the terminal.

---

## Optional Dependencies

The core tool (GUI + CLI) works with **zero pip packages**. Install these only if you need deployment features:

```bash
# Required for: pushing configs to CVP/CVaaS/eAPI
pip3 install requests

# Required for: YAML-based studio builder only
pip3 install pyyaml
```

### Quick test after install

```bash
# Verify requests is installed (for deploy)
python3 -c "import requests; print('requests OK')"

# Verify pyyaml is installed (for studio builder)
python3 -c "import yaml; print('pyyaml OK')"
```

---

## First Run Walkthrough

### 1. Open the GUI

```bash
cd dc-fabric-builder
python3 app.py
```

### 2. Fill in the basics

The GUI opens with defaults already filled in. At minimum:
- **Topology** — set your fabric name, spine/leaf counts
- **VRFs** — one default VRF "PROD" is pre-loaded
- **VLANs** — two default VLANs (10, 20) are pre-loaded

### 3. Generate configs

Click **Generate Configs ▶** in the top-right. The Output section shows per-device config files.

### 4. Save or deploy

- **Save All to Disk** — saves `.cfg` files to `output/<fabric_name>/`
- **Deploy** section — push directly to CVP/CVaaS

---

## Platform-Specific Notes

### Mac

Everything works out of the box. Mac comes with Python 3 pre-installed (macOS 12.3+).

```bash
python3 app.py
```

### Windows

1. Install Python from [python.org](https://www.python.org/downloads/) — **check "Add Python to PATH"** during installation
2. Open **Command Prompt** or **PowerShell**
3. Navigate to the folder:

```cmd
cd %USERPROFILE%\Downloads\dc-fabric-builder-main
python app.py
```

If `python` doesn't work, try `python3` or `py`:

```cmd
py app.py
```

### Linux (Ubuntu/Debian/CentOS)

```bash
# Install Python if not present
sudo apt install python3    # Ubuntu/Debian
sudo yum install python3    # CentOS/RHEL

# Clone and run
git clone https://github.com/vermanutan/dc-fabric-builder.git
cd dc-fabric-builder
python3 app.py
```

### WSL (Windows Subsystem for Linux)

Same as Linux — open your WSL terminal and follow the Linux steps.

---

## Folder Structure After Install

```
dc-fabric-builder/
├── app.py                  ← Run this to start the GUI
├── gui.html                ← Web frontend (served by app.py)
├── dc_fabric_builder.py    ← Core engine + CLI wizard
├── deploy.py               ← Push configs to CVP/CVaaS/eAPI
├── studio_builder.py       ← YAML-based manual IP studio
├── studio_template.yaml    ← Example YAML with explicit IPs
├── studio/                 ← CVaaS/CVP studio integration files
├── README.md               ← Project overview
├── GUIDE.md                ← Detailed user guide (every field explained)
├── INSTALL.md              ← This file
└── output/                 ← Generated configs appear here
```

---

## Updating to Latest Version

If you cloned from GitHub:

```bash
cd dc-fabric-builder
git pull
```

If you downloaded the ZIP, re-download and replace the files. Your `output/` folder and any saved `design.json` files won't be overwritten.

---

## Quick Reference

| What You Want | Command |
|--------------|---------|
| Start GUI | `python3 app.py` |
| CLI wizard | `python3 dc_fabric_builder.py` |
| Generate YAML template | `python3 studio_builder.py template --name dc1 --spines 2 --leaf-pairs 2` |
| Build from YAML | `python3 studio_builder.py build my_studio.yaml` |
| Deploy to CVP | `python3 deploy.py cvp --url https://cvp-ip --user admin --password pass --configs output/dc1/ --no-verify-ssl` |
| Deploy to CVaaS | `python3 deploy.py cvaas --url https://www.arista.io --token $TOKEN --configs output/dc1/` |
| Deploy via eAPI | `python3 deploy.py eapi --user admin --password admin --configs output/dc1/ --no-verify-ssl` |
| Dry run (any method) | Add `--dry-run` to any deploy command |

---

## Need Help?

- **GUIDE.md** — detailed explanation of every section and field
- **README.md** — feature overview and examples
- Open an issue on GitHub: [https://github.com/vermanutan/dc-fabric-builder/issues](https://github.com/vermanutan/dc-fabric-builder/issues)
