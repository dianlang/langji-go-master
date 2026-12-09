import os
import argparse
from configparser import Error as ConfigError
from config import WIKITEXT_PATH, WIKITEXT_SYNC_PATH


def init():
    # 初始化创建目录
    os.makedirs(WIKITEXT_PATH, exist_ok=True)
    os.makedirs(WIKITEXT_SYNC_PATH, exist_ok=True)


def build_parser():
    parser = argparse.ArgumentParser(description='GBF Wiki Bot (https://gbf.huijiwiki.com)')
    subparsers = parser.add_subparsers(title='sub modules', required=True)

    # 下载图片信息
    extract_parser = subparsers.add_parser('image', help='download all image')
    extract_parser.add_argument(
        'img_type', choices=('npc', 'skill', 'skin', 'summon', 'weapon',
                             'weapon_skill', 'item', 'leader', 'all')
    )
    extract_parser.set_defaults(callback='download_data_image')

    # 抓取游戏数据
    extract_parser = subparsers.add_parser('data', help='download game data')
    extract_parser.set_defaults(callback='download_game_data')

    # 重新下载数据
    extract_parser = subparsers.add_parser('reload', help='download game data')
    extract_parser.set_defaults(callback='reload_all_data')

    # 重新下载数据
    extract_parser = subparsers.add_parser('news', help='download game news')
    extract_parser.set_defaults(callback='download_all_news')

    # 抓取游戏数据
    extract_parser = subparsers.add_parser('find', help='find new game data')
    extract_parser.add_argument('find_order', nargs='?', default='new', type=str)
    extract_parser.set_defaults(callback='find_new_game_data')

    # 下载上传tabx数据
    extract_parser = subparsers.add_parser('tabx', help='wiki tabx updater')
    extract_parser.add_argument('command', choices=('download', 'upload'))
    extract_parser.set_defaults(callback='gbf_wiki_tabx_updater')

    # 更新WIKI页面
    extract_parser = subparsers.add_parser('wiki', help='wiki page updater')
    extract_parser.add_argument(
        'command', choices=('summon', 'weapon', 'item', 'char', 'leader', 'skin', 'anime', 'autodb')
    )
    extract_parser.set_defaults(callback='gbf_wiki_page_updater')

    # 更新必得数据
    extract_parser = subparsers.add_parser('gacha', help='gacha data update to wiki')
    extract_parser.set_defaults(callback='update_shabi')

    extract_parser = subparsers.add_parser('uplist', help='gacha uplist data update to wiki')
    extract_parser.set_defaults(callback='update_gachauplist')

    # 上传图片
    extract_parser = subparsers.add_parser('upload', help='upload all image')
    extract_parser.add_argument('path', type=str)
    extract_parser.set_defaults(callback='upload_image')

    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)

    # 帮助和参数检查不依赖第三方包，也不会创建输出目录。
    config_path = 'config.ini'
    if not os.path.isfile(config_path):
        parser.error('当前工作目录缺少 config.ini，请参考 config.ini.example。')

    from module_huiji.config_loader import config_loader

    try:
        cfg = config_loader(config_path)
    except (ConfigError, UnicodeError, OSError):
        # configparser 的异常可能包含原始配置行，不要将凭据输出到终端。
        parser.error('无法读取 config.ini，请检查 INI 格式和文件编码。')
    if not cfg:
        parser.error('config.ini 没有可用的配置，请参考 config.ini.example。')

    # 在配置验证后再导入业务模块；保留静态导入供 PyInstaller 分析。
    import module_gbf

    init()
    getattr(module_gbf, args.callback)(cfg, args)


if __name__ == '__main__':
    main()
