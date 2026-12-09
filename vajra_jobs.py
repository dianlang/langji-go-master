"""Allow-listed VajraGo tasks; no request can supply an executable or filesystem path."""
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace


@dataclass(frozen=True)
class Job:
    label: str
    group: str
    game: bool = False
    fields: tuple = ()


IMAGES = '图片资源'
DATA = '游戏与 Wiki 数据'
PREVIEWS = 'Wiki 变更预览'
JOBS = {
    'status': Job('更新状态 / Buff 图标', IMAGES),
    'skill': Job('更新技能图标', IMAGES, fields=('IMAGE.sk_start', 'IMAGE.sk_end')),
    'npc': Job('下载角色图片', IMAGES),
    'skin': Job('下载皮肤图片', IMAGES),
    'summon': Job('下载召唤石图片', IMAGES),
    'weapon': Job('下载武器图片', IMAGES),
    'weapon_skill': Job('下载武器技能图标', IMAGES, True),
    'item': Job('下载道具图片', IMAGES, fields=('TABX.item',)),
    'leader': Job('下载主角职业图片', IMAGES),
    'image-all': Job('依次下载全部图片', IMAGES, True, ('IMAGE.sk_start', 'IMAGE.sk_end', 'TABX.item')),
    'news': Job('抓取游戏公告', DATA, True),
    'data': Job('增量下载武器和召唤数据', DATA, True),
    'find-new': Job('查找新增武器和召唤', DATA, True),
    'find-old': Job('补查历史缺失 ID', DATA, True),
    'reload': Job('重新下载武器数据', DATA, True),
    'tabx-download': Job('备份 Wiki 表格（TABX）', DATA, fields=('TABX.list',)),
    'tabx-upload': Job('从本地 Excel 生成 TABX 预览', PREVIEWS, fields=('TABX.list',)),
    'wiki-summon': Job('预览召唤石页面与数据库', PREVIEWS, fields=('TABX.summon',)),
    'wiki-weapon': Job('预览武器页面与数据库', PREVIEWS, fields=('TABX.weapon',)),
    'wiki-item': Job('预览道具表格与数据库', PREVIEWS, fields=('TABX.item',)),
    'wiki-char': Job('预览角色数据库', PREVIEWS, fields=('TABX.character',)),
    'wiki-leader': Job('预览主角职业数据库', PREVIEWS, fields=('TABX.leader',)),
    'wiki-skin': Job('预览皮肤数据库', PREVIEWS, fields=('TABX.skin',)),
    'wiki-anime': Job('预览动画页面', PREVIEWS, True),
    'wiki-autodb': Job('预览全部自动数据库', PREVIEWS, fields=('TABX.weapon', 'TABX.summon', 'TABX.item', 'TABX.character', 'TABX.leader', 'TABX.skin')),
    'gacha': Job('预览必得记录', PREVIEWS, True),
    'uplist': Job('预览卡池 UP 记录', PREVIEWS, True),
    'upload': Job('预览待上传图片（IMAGE/new）', PREVIEWS),
}


def load_cfg():
    from configparser import ConfigParser
    path = Path('config.ini')
    data = path.read_bytes()
    parser = ConfigParser(interpolation=None)
    try:
        source = data.decode('utf-8-sig')
    except UnicodeDecodeError:
        source = data.decode('gbk')
    parser.read_string(source)
    return {section: dict(parser[section]) for section in parser.sections()}


def check_cfg(cfg, job):
    fields = list(job.fields)
    if job.game:
        fields.append('SIM.user_agent')
    for field in fields:
        section, name = field.split('.')
        if not cfg.get(section, {}).get(name, '').strip():
            raise ValueError(f'服务器缺少 {field}')
    if job.game and not Path('cookies.json').is_file():
        raise ValueError('服务器尚未配置游戏 cookies.json')
    if 'IMAGE.sk_start' in fields:
        start, end = (int(cfg['IMAGE'][k]) for k in ('sk_start', 'sk_end'))
        if not 0 < start <= end <= 9999999 or end - start > 5000:
            raise ValueError('技能图标每次最多扫描 5001 个 ID')
    if 'TABX.list' in fields:
        if any(not title.strip() or any(c in title for c in '/\\:*?\x00')
               for title in cfg['TABX']['list'].split(';')):
            raise ValueError('TABX.list 只允许分号分隔的表格名称，不是文件路径')


def dispatch(task):
    from config import DATA_PATH, EXCEL_PATH, WIKITEXT_PATH, WIKITEXT_SYNC_PATH, GBF_CDN_URL
    from module_gbf import game_data, game_image, wiki_tabx, wiki_updater
    from module_gbf.other import gacha_shabi, gacha_uplist
    from module_huiji.huijiWiki import HuijiWiki
    from vajra_wiki_preview import stage

    cfg = load_cfg()
    if JOBS[task].group == PREVIEWS:
        cfg.pop('WIKI', None)
        cfg['WIKI'] = {'username': '', 'password': ''}
    check_cfg(cfg, JOBS[task])
    for root in (DATA_PATH, EXCEL_PATH, WIKITEXT_PATH, WIKITEXT_SYNC_PATH):
        Path(root).mkdir(exist_ok=True)
    cfg.setdefault('SIM', {})
    for key, value in {
        'cookies_user': 'Default', 'miss_weapon_count': '0',
        'miss_summon_count': '0', 'download_miss_weapon': 'no',
        'download_miss_summon': 'no',
    }.items():
        cfg['SIM'].setdefault(key, value)
    if not JOBS[task].game:
        # Wiki generation with check_ver=False only needs existing local data.
        from requests.cookies import RequestsCookieJar
        cfg['_game_cookies'] = RequestsCookieJar()
    if task in game_image.DOWNLOAD_TYPE or task == 'image-all':
        cfg.update(wiki=HuijiWiki('gbf'), base_url=f'{GBF_CDN_URL}/assets/img/sp/')
        tasks = game_image.DOWNLOAD_TYPE if task == 'image-all' else (task,)
        results = [game_image.DOWNLOAD_TYPE[key](cfg) for key in tasks]
        return int(any(result is False for result in results))
    if task == 'wiki-anime':
        if any(not (Path(EXCEL_PATH) / name).is_file()
               for name in ('角色动画.xlsx', '角色列表.xlsx', '皮肤.xlsx')):
            raise ValueError('请先备份动画维护需要的三份 Excel 表格')
    if task == 'tabx-download':
        wiki_tabx.gbf_wiki_tabx_updater(cfg, SimpleNamespace(command='download'))
    elif task in ('news', 'data', 'reload'):
        {'news': game_data.download_all_news, 'data': game_data.download_game_data,
         'reload': game_data.reload_all_data}[task](cfg, SimpleNamespace())
    elif task in ('find-new', 'find-old'):
        game_data.find_new_game_data(cfg, SimpleNamespace(find_order=task[5:]))
    else:
        def generate():
            if task == 'tabx-upload':
                wiki_tabx.gbf_wiki_tabx_updater(cfg, SimpleNamespace(command='upload'))
            elif task.startswith('wiki-'):
                wiki_updater.gbf_wiki_page_updater(cfg, SimpleNamespace(command=task[5:]))
            else:
                {'gacha': gacha_shabi.update_shabi, 'uplist': gacha_uplist.update_gachauplist}[task](
                    cfg, SimpleNamespace())
        if task in ('wiki-weapon', 'wiki-summon'):
            # A generator writes a legacy sync cache even before the editor confirms.
            # Use a disposable copy so discarded previews can be regenerated.
            from shutil import copytree
            from tempfile import TemporaryDirectory
            from unittest.mock import patch
            from importlib import import_module
            mod = import_module(f'module_gbf.wiki.{task[5:]}')
            with TemporaryDirectory(prefix='vajra-review-') as tmp:
                sync = Path(tmp) / 'sync'
                copytree(WIKITEXT_SYNC_PATH, sync)
                with patch.object(mod, 'WIKITEXT_SYNC_PATH', str(sync)):
                    stage(task, generate)
        else:
            stage(task, None if task == 'upload' else generate)
    return 0
