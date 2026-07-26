bl_info = {
    "name": "Python Package Installer",
    "author": "DoRo With AI",
    "version": (1, 0, 0),
    "blender": (4, 2, 0),
    "location": "View3D > Sidebar (N) > Pkg Install",
    "description": "在 Blender 内部安装 Python 库，支持国内镜像源",
    "doc_url": "",
    "tracker_url": "",
    "category": "System",
    "support": "COMMUNITY",
}

import bpy
import sys
import os
import re
import subprocess
import threading
import importlib.metadata
from bpy.props import StringProperty, BoolProperty, EnumProperty, PointerProperty


# ============================================================
# 镜像源配置
# ============================================================

MIRROR_CHOICES = [
    ('TSINGHUA', "清华源 (Tsinghua)", "https://pypi.tuna.tsinghua.edu.cn/simple"),
    ('ALIYUN', "阿里云 (Aliyun)", "https://mirrors.aliyun.com/pypi/simple"),
    ('USTC', "中科大 (USTC)", "https://pypi.mirrors.ustc.edu.cn/simple"),
    ('TENCENT', "腾讯云 (Tencent)", "https://mirrors.cloud.tencent.com/pypi/simple"),
    ('HUAWEI', "华为云 (Huawei)", "https://mirrors.huaweicloud.com/repository/pypi/simple"),
    ('DOUBAN', "豆瓣 (Douban)", "https://pypi.douban.com/simple"),
    ('JD', "京东云 (JDCloud)", "https://mirrors.jd.com/pypi/simple"),
    ('NETEASE', "网易 (NetEase)", "https://mirrors.163.com/pypi/simple"),
    ('CUSTOM', "自定义 (Custom)", "使用自定义镜像地址"),
]

MIRROR_URLS = {
    'TSINGHUA': "https://pypi.tuna.tsinghua.edu.cn/simple",
    'ALIYUN': "https://mirrors.aliyun.com/pypi/simple",
    'USTC': "https://pypi.mirrors.ustc.edu.cn/simple",
    'TENCENT': "https://mirrors.cloud.tencent.com/pypi/simple",
    'HUAWEI': "https://mirrors.huaweicloud.com/repository/pypi/simple",
    'DOUBAN': "https://pypi.douban.com/simple",
    'JD': "https://mirrors.jd.com/pypi/simple",
    'NETEASE': "https://mirrors.163.com/pypi/simple",
}


# ============================================================
# 后台任务状态（模块级全局变量）
# ============================================================

_task_state = {
    "running": False,
    "output": "",
    "returncode": None,
    "action": "",
}

_timer_active = False


# ============================================================
# 辅助函数
# ============================================================

def _normalize_package_name(name):
    """去除版本限定符，返回纯包名（例如 'numpy>=1.20' -> 'numpy'）"""
    if not name:
        return ""
    return re.split(r'[<>=!~\[;@ ]', name.strip())[0].strip()


def get_installed_version(package_name):
    """检查包是否已安装，返回版本号字符串，未安装返回 None"""
    name = _normalize_package_name(package_name)
    if not name:
        return None
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None
    except Exception:
        return None


def _get_mirror_url(settings):
    """根据设置获取镜像 URL"""
    if not settings.use_mirror:
        return None
    if settings.mirror_choice == 'CUSTOM':
        url = settings.custom_mirror.strip()
        return url if url else None
    return MIRROR_URLS.get(settings.mirror_choice)


def _build_pip_command(package_name, mirror_url, upgrade=False):
    """构建 pip 安装命令"""
    cmd = [
        sys.executable, "-m", "pip", "install",
        "--no-input",
        "--progress-bar", "off",
        "--disable-pip-version-check",
    ]
    if upgrade:
        cmd.append("--upgrade")
    cmd.append(package_name)
    if mirror_url:
        cmd.extend(["-i", mirror_url])
        # 对 HTTPS 镜像添加 trusted-host，避免 SSL 证书问题
        if mirror_url.startswith("https://"):
            from urllib.parse import urlparse
            host = urlparse(mirror_url).hostname
            if host:
                cmd.extend(["--trusted-host", host])
    return cmd


def _run_pip_threaded(command, action_label, settings):
    """在后台线程运行 pip，通过定时器更新 UI"""
    global _task_state, _timer_active

    _task_state = {
        "running": True,
        "output": f"$ {' '.join(command)}\n\n",
        "returncode": None,
        "action": action_label,
    }

    env = os.environ.copy()
    env["PIP_DISABLE_PIP_VERSION_CHECK"] = "1"
    env["PIP_NO_INPUT"] = "1"

    def worker():
        try:
            creationflags = 0
            if os.name == 'nt':
                creationflags = subprocess.CREATE_NO_WINDOW
            process = subprocess.Popen(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding='utf-8',
                errors='replace',
                env=env,
                creationflags=creationflags,
            )
            for line in process.stdout:
                _task_state["output"] += line
            process.wait()
            _task_state["returncode"] = process.returncode
        except Exception as e:
            _task_state["output"] += f"\n错误: {e}\n"
            _task_state["returncode"] = -1
        finally:
            _task_state["running"] = False

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()

    if _timer_active:
        return  # 定时器已在运行

    _timer_active = True

    def timer_callback():
        global _timer_active
        try:
            if _task_state["running"]:
                # 强制 UI 重绘以更新日志
                for area in bpy.context.screen.areas:
                    area.tag_redraw()
                return 0.3  # 0.3 秒后再次检查

            # 任务完成
            rc = _task_state["returncode"]
            if rc == 0:
                _task_state["output"] += f"\n✓ {_task_state['action']} 成功完成。\n"
            else:
                _task_state["output"] += f"\n✗ {_task_state['action']} 失败 (退出码 {rc})。\n"

            # 刷新安装状态
            name = _normalize_package_name(settings.package_name)
            if name:
                version = get_installed_version(name)
                if version:
                    settings.installed_version = version
                    settings.is_installed = True
                else:
                    settings.installed_version = ""
                    settings.is_installed = False

            for area in bpy.context.screen.areas:
                area.tag_redraw()
        except Exception:
            pass
        finally:
            _timer_active = False
        return None  # 停止定时器

    bpy.app.timers.register(timer_callback, first_interval=0.3)


# ============================================================
# 属性组
# ============================================================

def _on_package_name_update(self, context):
    """当包名改变时自动检查是否已安装"""
    name = _normalize_package_name(self.package_name)
    if name:
        version = get_installed_version(name)
        if version:
            self.installed_version = version
            self.is_installed = True
        else:
            self.installed_version = ""
            self.is_installed = False
    else:
        self.installed_version = ""
        self.is_installed = False


class PkgInstallerSettings(bpy.types.PropertyGroup):
    package_name: StringProperty(
        name="包名",
        description="输入要安装的 Python 包名 (如 numpy, scipy 等)",
        default="",
        update=_on_package_name_update,
    )
    use_mirror: BoolProperty(
        name="使用镜像源",
        description="勾选后使用国内镜像加速安装",
        default=True,
    )
    mirror_choice: EnumProperty(
        name="镜像源",
        description="选择常用的国内镜像源",
        items=MIRROR_CHOICES,
        default='TSINGHUA',
    )
    custom_mirror: StringProperty(
        name="自定义镜像",
        description="输入自定义镜像地址 (如 https://pypi.example.com/simple)",
        default="",
    )
    installed_version: StringProperty(
        name="已安装版本",
        default="",
    )
    is_installed: BoolProperty(
        name="是否已安装",
        default=False,
    )
    target_version: StringProperty(
        name="指定版本",
        description="输入要安装的版本号 (如 1.21.0)；留空则安装最新版",
        default="",
    )


# ============================================================
# 操作器 (Operators)
# ============================================================

class PKGI_OT_check(bpy.types.Operator):
    """检查包是否已安装"""
    bl_idname = "pkgi.check"
    bl_label = "检查"
    bl_description = "检查该包是否已安装"

    def execute(self, context):
        settings = context.scene.pkgi_settings
        name = _normalize_package_name(settings.package_name)
        if not name:
            self.report({'WARNING'}, "请输入包名")
            return {'CANCELLED'}
        version = get_installed_version(name)
        if version:
            settings.installed_version = version
            settings.is_installed = True
            self.report({'INFO'}, f"{name} {version} 已安装")
        else:
            settings.installed_version = ""
            settings.is_installed = False
            self.report({'INFO'}, f"{name} 未安装")
        return {'FINISHED'}


class PKGI_OT_install(bpy.types.Operator):
    """安装 Python 包"""
    bl_idname = "pkgi.install"
    bl_label = "安装包"
    bl_description = "安装指定的 Python 包"

    def execute(self, context):
        settings = context.scene.pkgi_settings
        name = settings.package_name.strip()
        if not name:
            self.report({'WARNING'}, "请输入包名")
            return {'CANCELLED'}
        if _task_state["running"]:
            self.report({'WARNING'}, "有任务正在运行，请稍候")
            return {'CANCELLED'}
        mirror_url = _get_mirror_url(settings)
        cmd = _build_pip_command(name, mirror_url, upgrade=False)
        _run_pip_threaded(cmd, f"安装 {name}", settings)
        self.report({'INFO'}, f"正在安装 {name}...")
        return {'FINISHED'}


class PKGI_OT_update(bpy.types.Operator):
    """更新 Python 包到最新版本"""
    bl_idname = "pkgi.update"
    bl_label = "更新包"
    bl_description = "更新指定的 Python 包到最新版本"

    def execute(self, context):
        settings = context.scene.pkgi_settings
        name = settings.package_name.strip()
        if not name:
            self.report({'WARNING'}, "请输入包名")
            return {'CANCELLED'}
        if _task_state["running"]:
            self.report({'WARNING'}, "有任务正在运行，请稍候")
            return {'CANCELLED'}
        mirror_url = _get_mirror_url(settings)
        cmd = _build_pip_command(name, mirror_url, upgrade=True)
        _run_pip_threaded(cmd, f"更新 {name}", settings)
        self.report({'INFO'}, f"正在更新 {name}...")
        return {'FINISHED'}


class PKGI_OT_install_version(bpy.types.Operator):
    """安装指定版本的 Python 包"""
    bl_idname = "pkgi.install_version"
    bl_label = "安装指定版本"
    bl_description = "安装指定版本的 Python 包 (使用 package==version 格式)"

    def execute(self, context):
        settings = context.scene.pkgi_settings
        name = _normalize_package_name(settings.package_name)
        if not name:
            self.report({'WARNING'}, "请输入包名")
            return {'CANCELLED'}
        version = settings.target_version.strip()
        if not version:
            self.report({'WARNING'}, "请输入要安装的版本号")
            return {'CANCELLED'}
        if _task_state["running"]:
            self.report({'WARNING'}, "有任务正在运行，请稍候")
            return {'CANCELLED'}
        # 校验版本号格式（避免注入命令行参数）
        if not re.match(r'^[A-Za-z0-9_.\-+!~]+$', version):
            self.report({'WARNING'}, "版本号格式不合法")
            return {'CANCELLED'}
        spec = f"{name}=={version}"
        mirror_url = _get_mirror_url(settings)
        cmd = _build_pip_command(spec, mirror_url, upgrade=False)
        _run_pip_threaded(cmd, f"安装 {spec}", settings)
        self.report({'INFO'}, f"正在安装 {spec}...")
        return {'FINISHED'}


class PKGI_OT_clear_log(bpy.types.Operator):
    """清除输出日志"""
    bl_idname = "pkgi.clear_log"
    bl_label = "清除日志"
    bl_description = "清除输出日志"

    def execute(self, context):
        global _task_state
        if _task_state["running"]:
            self.report({'WARNING'}, "有任务正在运行，无法清除")
            return {'CANCELLED'}
        _task_state["output"] = ""
        _task_state["returncode"] = None
        _task_state["action"] = ""
        return {'FINISHED'}


# ============================================================
# UI 面板
# ============================================================

class PKGI_PT_panel(bpy.types.Panel):
    bl_label = "Python 包安装器"
    bl_idname = "PKGI_PT_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Pkg Install"

    def draw(self, context):
        layout = self.layout
        settings = context.scene.pkgi_settings

        # ---- 包名输入 ----
        col = layout.column(align=True)
        col.label(text="包名 (Package Name):")
        row = col.row(align=True)
        row.prop(settings, "package_name", text="")
        row.operator("pkgi.check", text="", icon='VIEWZOOM')

        # ---- 已安装状态显示 ----
        name = settings.package_name.strip()
        if name and settings.is_installed:
            box = layout.box()
            box.label(text="已安装 (Installed):", icon='CHECKMARK')
            box.label(text=f"  当前版本: {settings.installed_version}")
            box.operator("pkgi.update", text="更新到最新版本 (Update)", icon='FILE_REFRESH')

            # 指定版本安装（切换/降级/升级到任意版本）
            box.separator()
            box.label(text="指定版本安装 (Install Version):")
            row = box.row(align=True)
            row.prop(settings, "target_version", text="")
            row.operator("pkgi.install_version", text="安装", icon='CONSOLE')
        elif name and not settings.is_installed:
            box = layout.box()
            box.label(text="未安装 (Not Installed)", icon='X')

        # ---- 镜像设置 ----
        layout.separator()
        box = layout.box()
        box.label(text="镜像设置 (Mirror):", icon='URL')
        box.prop(settings, "use_mirror", text="使用镜像源")
        if settings.use_mirror:
            box.prop(settings, "mirror_choice", text="")
            if settings.mirror_choice == 'CUSTOM':
                box.prop(settings, "custom_mirror", text="")

        # ---- 安装按钮 ----
        layout.separator()
        col = layout.column(align=True)
        col.scale_y = 1.4
        col.operator("pkgi.install", text="安装包 (Install)", icon='IMPORT')

        # ---- 输出日志 ----
        if _task_state["output"] or _task_state["running"]:
            layout.separator()
            box = layout.box()

            header_row = box.row(align=True)
            if _task_state["running"]:
                header_row.label(text="运行中 (Running)...", icon='RENDER_ANIMATION')
            else:
                rc = _task_state["returncode"]
                if rc == 0:
                    header_row.label(text="完成 (Done)", icon='CHECKMARK')
                elif rc is not None:
                    header_row.label(text="失败 (Failed)", icon='ERROR')
                else:
                    header_row.label(text="输出日志 (Log):", icon='CONSOLE')

            if not _task_state["running"] and _task_state["output"]:
                header_row.operator("pkgi.clear_log", text="", icon='X')

            # 显示最后几行输出
            output = _task_state["output"]
            lines = [l for l in output.split('\n') if l.strip()]
            display_lines = lines[-20:] if len(lines) > 20 else lines
            for line in display_lines:
                # 截断过长的行
                display = line[:120] if len(line) > 120 else line
                box.label(text=display)


# ============================================================
# 注册
# ============================================================

classes = (
    PkgInstallerSettings,
    PKGI_OT_check,
    PKGI_OT_install,
    PKGI_OT_update,
    PKGI_OT_install_version,
    PKGI_OT_clear_log,
    PKGI_PT_panel,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.pkgi_settings = PointerProperty(type=PkgInstallerSettings)


def unregister():
    del bpy.types.Scene.pkgi_settings
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()
