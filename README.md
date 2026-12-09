# 说明

VajraGo是用于抓取[碧蓝幻想中文维基](https://gbf.huijiwiki.com)所需的数据、图片资源，以及协助进行Wiki更新的小工具

# 安装
最高测试过的环境版本为[Python 3.9.10(64-bit)](https://www.python.org/downloads/release/python-3910/)

```bash
pip install -r requirements.txt
```

# 配置文件
复制 [config.ini.example](config.ini.example) 为 `config.ini`，放在运行命令时的工作目录下，按所用功能填写。可使用 UTF-8（含 BOM）或 GBK。

- 游戏数据命令（`data`、`find`、`reload`、`news`）需要填写 `[SIM]`，并在工作目录准备本地 `cookies.json`。
- Wiki 登录或上传命令需要填写 `[WIKI]`；涉及 Tabx 时也要填写相应的 `[TABX]` 页面名。
- `image skill` 要填写 `[IMAGE]` 的技能 ID 起止范围；`image item` 要填写 `[TABX]` 的 `item`。
- `config.ini` 和 `cookies.json` 含凭据，不要提交到 Git 或分享给他人。

# 功能使用

查看帮助不需要配置，也不会创建输出目录：

```bash
python vajra_go.py --help
python vajra_go.py image --help
python vajra_go.py wiki --help
```

`wiki` 需要显式指定目标（例如 `wiki item`）；`tabx` 需要指定 `download` 或 `upload`。Wiki 写入和上传命令会修改线上内容，不要用它们做启动测试。

离线回归测试：

```bash
python -m unittest discover -s tests -v
```

# 打包
脚本使用pyinstaller打包，打包指令附于pack.bat中

```bash
venv\Scripts\pyinstaller -c --onefile --version-file "VERSION_INFO" --workpath "build" --distpath "dist" --icon="res\vajra.ico" -y "vajra_go.py"
```
