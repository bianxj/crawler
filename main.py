import requests
from bs4 import BeautifulSoup
from urllib.parse import urljoin
import re
import concurrent.futures
import mysql.connector
from mysql.connector import Error
import os
import shutil
import cutlet
from urllib.parse import quote
import qbittorrentapi
import time
import subprocess
import psutil
from enum import Enum
from itertools import groupby

#磁力链接配置
conn_info = dict(
    host="localhost",
    port=7878,
    username="admin",
    password="adminadmin",
)
qbt_client = qbittorrentapi.Client(**conn_info)

# 数据库连接配置
DB_CONFIG = {
    'host': 'localhost',
    'user': 'bangumi',
    'password': '11111111',
    'database': 'bangumi'
}

# 番剧文件根目录
BANGUMI_ROOT_DIR = "/home/bianxj/bangumi"
# 信息爬取页面地址
BASE_URL = "https://bgmlist.com/archive"
# 资源搜集网站
MEGNET_RESOURCE_URL = "https://nyaa.si/?f=0&c=0_0&q="
# https://nyaa.si/?f=0&c=0_0&q=VCB-Studio+%E9%80%B2%E6%92%83%E3%81%AE%E5%B7%A8%E4%BA%BA&s=size&o=desc

# 保留资源获取地址,其他无效
ANIME_SEARCH_INFO_URL = "https://anidb.net/perl-bin/animedb.pl?show=json&action=search&type=anime&query="

COMPRESS_GROUP_LIST = [
    "VCB-Studio",
    "LoliHouse",
    "ANK-Raws",
    "LittleBakas%21",
    "Moozzi2",
    "ReinForce"
]

DEFAULT_SERIES = "未定义"


class DownloadStatus(Enum):
    """下载状态枚举"""
    PENDING = "pending"        # 等待下载
    DOWNLOADING = "downloading" # 下载中
    COMPLETED = "completed"     # 已完成
    NORESOURCE = "noresource"   # 无资源

class AnimeEpisodeType(Enum):
    """动漫剧集类型"""
    TV = "TV"       # TV
    OVA = "OVA"     # OVA
    OAD = "OAD"     # OAD
    MOVIE = "MOVIE" # 剧场版

class AnimeStatus(Enum):
    """动漫状态"""
    Currently_Airing = "Currently Airing"   #未完结
    Finished_Airing = "Finished Airing"     #已完结

# 以下为实现代码，需要重新整理
def fetch_page(url):
    """发送HTTP请求并返回解析后的BeautifulSoup对象"""
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/58.0.3029.110 Safari/537.3'
    }

    for attempt in range(3):  # 最多尝试3次
        try:
            response = requests.get(url, headers=headers)
            response.raise_for_status()
            response.encoding = 'utf-8'
            return BeautifulSoup(response.text, 'html.parser')
        except requests.exceptions.RequestException as e:
            print(f"Error fetching {url} (attempt {attempt + 1}/3): {e}")
            if attempt < 2:  # 如果不是最后一次尝试，则等待后重试
                time.sleep(1)
            else:
                print(f"Failed to fetch {url} after 3 attempts")
                return None
    # try:
    #     response = requests.get(url, headers=headers)
    #     response.raise_for_status()
    #     response.encoding = 'utf-8'
    #     return BeautifulSoup(response.text, 'html.parser')
    # except requests.exceptions.RequestException as e:
    #     print(f"Error fetching {url}: {e}")
    #     return None

# 数据库操作 Start
def clear_database_tables():
    """
    清空 bangumi 数据库中的所有表，并删除它们。
    先删除依赖表，再删除主表。
    """
    try:
        connection = mysql.connector.connect(**DB_CONFIG)
        cursor = connection.cursor()

        # 禁用外键约束检查，以便可以删除具有外键引用的表
        cursor.execute("SET FOREIGN_KEY_CHECKS = 0;")
        connection.commit()

        cursor.execute("SHOW TABLES")
        tables = cursor.fetchall()
        
        if not tables:
            print(f"数据库中没有任何表")
            return
        
        print(f"找到 {len(tables)} 个表，开始删除...")
        
        # 3. 逐个删除表
        for table in tables:
            table_name = table[0]
            try:
                cursor.execute(f"DROP TABLE IF EXISTS `{table_name}`")
                print(f"✅ 已删除: {table_name}")
            except Exception as e:
                print(f"❌ 删除失败 {table_name}: {e}")
        
        # 4. 提交事务
        connection.commit()
        
        # 5. 启用外键检查
        cursor.execute("SET FOREIGN_KEY_CHECKS = 1")
        
        print(f"\n🎉 所有表删除完成！共删除 {len(tables)} 个表")

        # tables_to_drop = ["bangumi_video", "bangumi_extra_info", "bangumi_local_data", "bangumi_main"]

        # for table in tables_to_drop:
        #     try:
        #         # 尝试删除表
        #         cursor.execute(f"DROP TABLE IF EXISTS {table}")
        #         connection.commit()
        #         print(f"Table '{table}' dropped successfully.")
        #     except Error as e:
        #         print(f"Error dropping table '{table}': {e}")
        
        # # 重新启用外键约束检查
        # cursor.execute("SET FOREIGN_KEY_CHECKS = 1;")
        # connection.commit()

        # cursor.close()
        # connection.close()
        print("Database tables cleared and dropped successfully.")
    except Error as e:
        print(f"Error connecting to database or clearing tables: {e}")

def init_database():
    # 初始化bangumi数据库
    try:
        connection = mysql.connector.connect(**DB_CONFIG)
        cursor = connection.cursor()

        # 番剧系列表
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS anime_series (
            id INT AUTO_INCREMENT PRIMARY KEY,
            title VARCHAR(255)
        )
        """)
        connection.commit()

        # 番剧主表
        # 记录季度数 series_number
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS anime_main (
            id INT AUTO_INCREMENT PRIMARY KEY,
            series_id INT,
            title VARCHAR(255),
            anime_title VARCHAR(255),
            anime_chinese_title VARCHAR(255),
            year INT,
            season INT,
            series_number INT,           
            episodes VARCHAR(255),
            episode_type VARCHAR(255),
            release_date VARCHAR(255),
            bangumi_tv_url VARCHAR(255),
            anime_cover_url VARCHAR(255),
            status VARCHAR(50),
            magnet_url VARCHAR(255),
            FOREIGN KEY (series_id) REFERENCES anime_series(id)
        )
        """)
        connection.commit()

        # 视频表用于存放视频信息
        # download_status pending noresource wait downloading complete
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS anime_video (
            id INT AUTO_INCREMENT PRIMARY KEY,
            anime_id INT,
            episode VARCHAR(255),
            episode_from_bangumi VARCHAR(255),
            magnet_url VARCHAR(255),
            download_status VARCHAR(255), 
            FOREIGN KEY (anime_id) REFERENCES anime_main(id)
        )
        """)
        connection.commit()


        # # 剧集的额外信息 该表暂时不用 如果要使用数据基本从《番组计划》中获取
        # cursor.execute("""
        # CREATE TABLE IF NOT EXISTS bangumi_extra_info (
        #     id INT AUTO_INCREMENT PRIMARY KEY,
        #     bangumi_id INT,
        #     alias_name VARCHAR(255),
        #     FOREIGN KEY (bangumi_id) REFERENCES bangumi_main(id)
        # )
        # """)
        # connection.commit()

        cursor.close()
        connection.close()
        print("Database initialized successfully.")
    except Error as e:
        print(f"Error initializing database: {e}")

def search_anime_info(title, year, season):
    """检查数据库中是否已经存在相同组合的数据"""
    try:
        connection = mysql.connector.connect(**DB_CONFIG)
        cursor = connection.cursor()
        query = """
        SELECT id , bangumi_tv_url , episodes FROM anime_main
        WHERE title = %s AND year = %s AND season = %s
        """
        cursor.execute(query, (title, year, season,))
        result = cursor.fetchone()
        if result:
            return result[0]
        else:
            return None
    except Error as e:
        print(f"Error checking if data")

def insert_bangumi_main_data(series_id,title,anime_title,anime_chinese_title,year,season,episodes,episode_type,release_date,bangumi_tv_url,anime_cover_url):
    # 数据插入至数据库

    try:
        connection = mysql.connector.connect(**DB_CONFIG)
        cursor = connection.cursor()
        query = """
        INSERT INTO anime_main (series_id,title,anime_title,anime_chinese_title,year,season,episodes,episode_type,release_date,bangumi_tv_url,anime_cover_url)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """
        cursor.execute(query, (series_id,title,anime_title,anime_chinese_title,year,season,episodes,episode_type,release_date,bangumi_tv_url,anime_cover_url))
        connection.commit()

        bangumi_id = cursor.lastrowid
        cursor.close()
        connection.close()
        print(f"{title} insert into anime_main")
        return bangumi_id
    except Error as e:
        print(f"Error inserting data: {e}")

def search_anime_series(title):
    try:
        connection = mysql.connector.connect(**DB_CONFIG)
        cursor = connection.cursor()
        query = """
        SELECT id FROM anime_series
        WHERE title = %s
        """
        cursor.execute(query, (title,))
        result = cursor.fetchone()
        if result:
            return result[0]
        else:
            return None
    except Error as e:
        print(f"Error checking if data")

def insert_anime_series(title):
    # 数据插入至数据库
    try:
        connection = mysql.connector.connect(**DB_CONFIG)
        cursor = connection.cursor()
        query = """
        INSERT INTO anime_series (title)
        VALUES (%s)
        """
        cursor.execute(query, (title,))
        connection.commit()

        series_id = cursor.lastrowid
        cursor.close()
        connection.close()
        print(f"{title} insert into anime_series")
        return series_id
    except Error as e:
        print(f"Error inserting data: {e}")


def check_if_video_id_exists(bangumi_id):
    try:
        connection = mysql.connector.connect(**DB_CONFIG)
        cursor = connection.cursor()
        query = """
        SELECT 1 FROM bangumi_video
        WHERE bangumi_id = %s
        """
        cursor.execute(query, (bangumi_id))
        result = cursor.fetchone()
        return result is not None
    except Error as e:
        print(f"Error checking if data ${e}")


def insert_anime_video(anime_id, episodes, episode_numbers):
    """
    将番剧的剧集数据插入到数据库中。
    参数:
    bangumi_id: 番剧主键ID
    episodes: 预期总集数 (例如 12)
    episode_numbers: 从 Bangumi.tv 页面提取的实际集数列表 (例如 ['01', '02', '03'])
    """
    try:
        connection = mysql.connector.connect(**DB_CONFIG)
        cursor = connection.cursor()

        data_to_insert = []
        
        # 判断 episode_numbers_from_bangumi 的个数与 episodes_count 是否一致
        use_bangumi_numbers = (len(episode_numbers) == episodes)

        for i in range(1, episodes + 1):
            # episode_number 始终是递增的整数 (1, 2, 3...)
            # episode_from_bangumi 根据条件选择
            episode_original_str = None
            if use_bangumi_numbers:
                # 如果一致，则使用从 Bangumi.tv 获取的原始集数
                episode_original_str = episode_numbers[i - 1]
            else:
                # 否则，episode_from_bangumi 与 episode_number 保持一致，格式化为两位数字
                episode_original_str = i

            data_to_insert.append((
                anime_id,
                i,                          # episode_number
                episode_original_str,       # episode_from_bangumi
                DownloadStatus.PENDING.value                  # download_status (初始为 'pending')
            ))
        
        if data_to_insert:
            query = """
            INSERT INTO anime_video (anime_id, episode, episode_from_bangumi, download_status)
            VALUES (%s, %s, %s, %s)
            """
            cursor.executemany(query, data_to_insert)
            connection.commit()
            print(f"Inserted {len(data_to_insert)} new video episodes for anime_id: {anime_id}")
        else:
            print(f"All episodes for anime_id: {anime_id} already exist or episodes_count is 0.")
        
        cursor.close()
        connection.close()
    except Error as e:
        print(f"Error inserting video data for anime_id {anime_id}: {e}")

def search_no_series_data(series_id):
    #查找未分类的数据
    connection = None
    cursor = None
    try:
        connection = mysql.connector.connect(**DB_CONFIG)
        cursor = connection.cursor()

        query = """
        SELECT title , bangumi_tv_url , episode_type FROM anime_main where series_id = %s order by LEFT(title, 1) COLLATE utf8mb4_unicode_ci , year , season
        """
        cursor.execute(query, (series_id,))
        result = cursor.fetchall()
        return result
    except Exception as e:
        print(f"Error in search no series: ${e}")
    finally:
        if cursor:
            cursor.close()
        if connection and connection.is_connected():
            connection.close()
            
# 查找未完结的动漫
def search_anime_not_finished():
    #查找未完结的动漫
    connection = None
    cursor = None
    try:
        connection = mysql.connector.connect(**DB_CONFIG)
        cursor = connection.cursor()

        query = """
        SELECT id , title , bangumi_tv_url , episode_type FROM anime_main where status != %s OR status IS NULL
        """
        cursor.execute(query,(AnimeStatus.Finished_Airing.value,))
        result = cursor.fetchall()
        return result
    except Exception as e:
        print(f"Error in search no series: ${e}")
    finally:
        if cursor:
            cursor.close()
        if connection and connection.is_connected():
            connection.close()

# 查找已完结的动漫
def search_anime_finished():
    #查找已完结的动漫
    connection = None
    cursor = None
    try:
        connection = mysql.connector.connect(**DB_CONFIG)
        cursor = connection.cursor()
        query = """
        SELECT id , anime_title FROM anime_main where status = %s
        """
        cursor.execute(query,(AnimeStatus.Finished_Airing.value,))
        result = cursor.fetchall()
        return result
    except Exception as e:
        print(f"Error in search finished anime: ${e}")
    finally:
        if cursor:
            cursor.close()
        if connection and connection.is_connected():
            connection.close()

# 将磁力链接插入至anime_main表
def update_anime_magnet(id,magnet_link):
    #查找已完结的动漫
    connection = None
    cursor = None
    try:
        connection = mysql.connector.connect(**DB_CONFIG)
        cursor = connection.cursor()
        query = """
            UPDATE anime_main 
            SET magnet_url = %s 
            WHERE id = %s
        """
        cursor.execute(query,(magnet_link,id,))
        connection.commit()
    except Exception as e:
        print(f"Error in search finished anime: ${e}")
    finally:
        if cursor:
            cursor.close()
        if connection and connection.is_connected():
            connection.close()

# 数据库操作 End


def extract_archive_sections(soup):
    """从主页面中提取archive_section标签"""
    return soup.find_all('section', class_=re.compile(r'^archive_section__'))

def extract_links(section, base_url):
    """从archive_section中提取链接"""
    links = []
    list_items = section.find('ol', class_=re.compile(r'^archive_sectionList__')).find_all('li')
    for item in list_items:
        link = item.find('a', href=True)
        if link:
            href = link['href']
            full_url = urljoin(base_url, href)
            links.append((full_url))
    return links

def extract_year_and_season(url):
    """从URL中提取年份和季度"""
    match = re.match(r'https://bgmlist\.com/archive/(\d{4})q(\d)', url)
    if match:
        year = match.group(1)
        season = match.group(2)
        return year, season
    return None, None


def extract_bangumi_details(executor,futures,subpage_soup,series_id , year , season):
    """从子页面中提取番剧标题和副标题"""
    list = subpage_soup.find_all('article', class_=re.compile(r'^BangumiItemTable_item__'))
    for item in list:
        futures.append(executor.submit(extract_bangumi_detail, item,series_id,year,season))

def extract_bangumi_detail(item,series_id,year,season):
    # 根据年和季度 获取当季番剧的详细信息
    title_tag = item.find_next('h3', class_=re.compile(r'^BangumiItem_title__'))
    title = title_tag.get_text(strip=True) if title_tag else "title not found"

    bangumi_info = search_anime_info(title, year, season)
    anime_id = ""
    bangumi_info_url = None
    if bangumi_info is None:

        info_list = item.find('div', class_=re.compile(r'^BangumiItem_info__')).find_all('a', href=True)
        for info in info_list:
            if info.get_text(strip=True) == "番组计划" :
                bangumi_info_url = info['href']

                if bangumi_info_url is not None:
                    bangumi_soup = fetch_bagumi_tv_page(bangumi_info_url)
                    if bangumi_soup is not None:
                        anime_title , anime_chinese_title , episodes , episode_type , release_date , anime_cover_url , episode_numbers = extract_bangumi_extra_data(bangumi_soup)
                        anime_id = insert_bangumi_main_data(series_id, title, anime_title , anime_chinese_title ,year,season, episodes , episode_type.value , release_date ,bangumi_info_url, anime_cover_url)

                        insert_anime_video(anime_id,episodes,episode_numbers)
                    else:
                        print(f"Data for {title} in {year}Q{season} bangumi_tv page cannot open.")            
                else:
                    print(f"Data for {title} in {year}Q{season} have no bangumi_info_url.")  
                return
    # else: 
    #     if check_if_video_id_exists(anime_id) is None:
    #         bangumi_soup = fetch_bagumi_tv_page(bangumi_info_url)
    #         if bangumi_soup is not None:
    #             episode_numbers = extract_bangumi_episode_numbers(bangumi_soup)
    #             insert_anime_video(anime_id,episodes,episode_numbers)

def fetch_bagumi_tv_page(bangumi_info_url):
    soup = fetch_page(bangumi_info_url)
    div = soup.find('div', class_='message')
    h2 = div.find('h2') if div else None
    text = h2.get_text(strip=True) if h2 else ""
    if text == '呜咕，出错了':
        soup = None
    return soup


# def generate_bangumi_local_data(bangumi_id):
#     bangumi_dir = os.path.join(BANGUMI_ROOT_DIR, str(bangumi_id))
#     # download_image(f"https:{cover_url}","cover.jpg",bangumi_dir)
#     insert_bangumi_local_data(bangumi_id,bangumi_dir)
        
def download_image(url, filename, directory):
    """下载图片并保存到本地文件"""
    import os
    try:
        response = requests.get(url, stream=True)
        response.raise_for_status()
        file_path = os.path.join(directory, filename)
        with open(file_path, 'wb') as file:
            for chunk in response.iter_content(chunk_size=8192):
                file.write(chunk)
        print(f"Image downloaded and saved as {file_path}")
    except requests.exceptions.RequestException as e:
        print(f"Error downloading image: {e}")

def extract_bangumi_episode_numbers(bangumi_soup):
    # 提取动画数量
    episode_numbers = None
    bangumi_info = bangumi_soup.find('div', id='bangumiInfo')
    if bangumi_info :
        episode_numbers = []
        # 提取章节列表
        list_item = bangumi_soup.find('ul', class_='prg_list').find_all('li')
        for item in list_item:
            if 'subtitle' in item.get('class', []):
                break
            episode_numbers.append(item.find('a').get_text(strip=True))
    return episode_numbers

def extract_bangumi_cover_url(bangumi_soup):
    # 提取封面URL
    cover_url = None
    bangumi_info = bangumi_soup.find('div', id='bangumiInfo')
    if bangumi_info :
        cover_tag = bangumi_info.find('img', class_='cover')
        cover_url = cover_tag['src'] if cover_tag else "Cover not found"
    return cover_url

def extract_bangumi_extra_data(bangumi_soup):
    #从bangumi.tv获取相应的信息
# anime_title,anime_chinese_title,episodes,episode_type,release_date,anime_cover_url

    anime_title = None
    anime_chinese_title = None
    episodes = None
    episode_type = None
    release_date = None
    anime_cover_url = None

    episode_numbers = None

    # 提取标题
    h1_tag = bangumi_soup.select_one('h1.nameSingle a')
    anime_title = h1_tag.get_text(strip=True) if h1_tag else ''
    anime_chinese_title = h1_tag['title'] if h1_tag else ''

    small_tag = bangumi_soup.select_one('h1.nameSingle small')
    small_tag_value = small_tag.get_text(strip=True) if small_tag else ''

    # 提取剧集类型
    if small_tag_value == 'TV':
        episode_type = AnimeEpisodeType.TV
    elif small_tag_value == '剧场版':
        episode_type = AnimeEpisodeType.MOVIE
    else:
        if re.search(r'\bOAD\b', anime_title):
            episode_type = AnimeEpisodeType.OAD
        elif re.search(r'\bOVA\b', anime_title):
            episode_type = AnimeEpisodeType.OVA
        elif small_tag_value == 'OAD':
            episode_type = AnimeEpisodeType.OAD
        elif small_tag_value == 'OVA':
            episode_type = AnimeEpisodeType.OVA
        else:
            episode_type = AnimeEpisodeType.OAD

    bangumi_info = bangumi_soup.select_one('div#bangumiInfo')
    if bangumi_info :
        # 提取封面
        cover_tag = bangumi_info.select_one('img.cover')
        anime_cover_url = cover_tag['src'] if cover_tag else ''

        # 提取话数
        episode_info = bangumi_info.find('span', string='话数: ')
        episodes = episode_info.find_parent().get_text(strip=True).split(':')[1] if episode_info else None

        try:
            episodes = int(episodes) if episodes is not None else None
        except ValueError:
            episodes = None

        # 提取日期
        if episode_type == AnimeEpisodeType.TV:
            date_info = bangumi_info.find('span', string='放送开始: ')    
        elif episode_type == AnimeEpisodeType.MOVIE:
            date_info = bangumi_info.find('span', string='上映年度: ')
        else:
            date_info = bangumi_info.find('span', string='发售日: ')

        release_date = date_info.find_parent().get_text(strip=True).split(':')[1] if date_info else ''
        

    episode_numbers = []
    # 提取章节列表
    if episodes is None or episodes < 100:
        list_item = bangumi_soup.find('ul', class_='prg_list').find_all('li')
        for item in list_item:
            if 'subtitle' in item.get('class', []):
                break
            number = item.find('a').get_text(strip=True)
            if number is not None:
                try:
                    number = int(number)
                    episode_numbers.append(number)
                except ValueError:
                    continue

    if episodes is None:
        if len(episode_numbers) > 0:
            episodes = len(episode_numbers)
        else:
            episodes = 1

    return anime_title , anime_chinese_title , episodes , episode_type , release_date , anime_cover_url , episode_numbers


# def generate_video_data(bangumi_id,episodes,episode_numbers):
#     insert_bangumi_video_data(bangumi_id, episodes)

# def check_if_video_exists(bangumi_id, episode):
#     """检查数据库中是否已经存在相同组合的数据"""
#     try:
#         connection = mysql.connector.connect(**DB_CONFIG)
#         cursor = connection.cursor()
#         query = """
#         SELECT 1 FROM bangumi_video
#         WHERE bangumi_id = %s AND episode = %s
#         """
#         cursor.execute(query, (bangumi_id, f"episode{episode}.mp4"))
#         result = cursor.fetchone()
#         return result is not None
#     except Error as e:
#         print(f"Error checking if data ${e}")


# def insert_bangumi_video_data(bangumi_id, episodes):
#     try:
#         connection = mysql.connector.connect(**DB_CONFIG)
#         cursor = connection.cursor()
        
#         # 生成要插入的数据列表
#         data_to_insert = [(bangumi_id, i) for i in range(1, episodes + 1)]
        
#         query = """
#         INSERT INTO bangumi_video (bangumi_id, episode)
#         VALUES (%s, %s)
#         """
        
#         # 使用 executemany 批量插入数据
#         cursor.executemany(query, data_to_insert)
#         connection.commit()
        
#         cursor.close()
#         connection.close()
#     except Error as e:
#         print(f"Error inserting video data: {e}")

# def clear_database_tables():
#     """清空 bangumi 数据库中的三张表"""
#     try:
#         connection = mysql.connector.connect(**DB_CONFIG)
#         cursor = connection.cursor()
        
#         # 清空 bangumi_video 表
#         try:
#             cursor.execute("DELETE FROM bangumi_video")
#         except Error as e:
#             print(f"Error clearing bangumi_video table: {e}")
#         # 清空 bangumi_extra 表
#         try:
#             cursor.execute("DELETE FROM bangumi_extra")
#         except Error as e:
#             print(f"Error clearing bangumi_extra table: {e}")
#         # 清空 bangumi_main 表
#         try:
#             cursor.execute("DELETE FROM bangumi_main")
#         except Error as e:
#             print(f"Error clearing bangumi_main table: {e}")
        
#         # 删除 bangumi_video 表
#         try:
#             cursor.execute("DROP TABLE IF EXISTS bangumi_video")
#         except Error as e:
#             print(f"Error dropping bangumi_video table: {e}")
#         # 删除 bangumi_extra 表
#         try:
#             cursor.execute("DROP TABLE IF EXISTS bangumi_extra")    
#         except Error as e:
#             print(f"Error dropping bangumi_extra table: {e}")
#         # 删除 bangumi_main 表
#         try:
#             cursor.execute("DROP TABLE IF EXISTS bangumi_main")
#         except Error as e:
#             print(f"Error dropping bangumi_main table: {e}")

#         connection.commit()
#         cursor.close()
#         connection.close()
#         print("Database tables cleared successfully.")
#     except Error as e:
#         print(f"Error clearing database tables: {e}")

def clear_bangumi_root_dir():
    """删除 BANGUMI_ROOT_DIR 目录下的所有目录与文件"""
    try:
        for root, dirs, files in os.walk(BANGUMI_ROOT_DIR, topdown=False):
            for name in files:
                file_path = os.path.join(root, name)
                os.remove(file_path)
            for name in dirs:
                dir_path = os.path.join(root, name)
                shutil.rmtree(dir_path)
        print(f"All directories and files in {BANGUMI_ROOT_DIR} have been deleted.")
    except Exception as e:
        print(f"Error clearing BANGUMI_ROOT_DIR: {e}")


def translate_to_english(japanese_text):
    katsu = cutlet.Cutlet()
    return katsu.romaji(japanese_text)
    # translator = Translator(from_lang='ja', to_lang='en')
    # translation = translator.translate(japanese_text)
    # return translation

def search_bangumi_extra_url():
    try:
        with mysql.connector.connect(**DB_CONFIG) as connection:
            with connection.cursor() as cursor:
                query = """
                SELECT id, bangumi_extra_url FROM bangumi_main where bangumi_extra_url is not null
                """
                cursor.execute(query)
                result = cursor.fetchall()
                return result
    except Error as e:
        print(f"Error search bangumi_extra_url")

def search_pending_video():
    try:
        with mysql.connector.connect(**DB_CONFIG) as connection:
            with connection.cursor() as cursor:
                query = """
                SELECT t2.id, t1.bangumi_chinese_title , t2.episode , t2.episode_from_bangumi FROM bangumi_main t1, bangumi_video t2 where t1.id = t2.bangumi_id and t2.download_status = %s
                """
                cursor.execute(query, (DownloadStatus.PENDING.value,))
                result = cursor.fetchall()
                return result
    except Error as e:
        print(f"Error search pending_video")

def extract_bangumi_alias_name(bangumi_id,bangumi_extra_url):
    soup = fetch_page(bangumi_extra_url)
    container = soup.find('li',class_='sub_container')
    alias_name_list = []
    if container:
        items = container.find_all('li')
        if items:
            for item in items:
                try:
                    span = item.find('span', class_='tip')
                    if span:
                        span.decompose()  # 去除 span 标签及其内容
                except:
                    print(f"Error search {bangumi_id} : {item}")
                # 获取去除 span 标签后的文本内容
                alias_name = item.get_text(strip=True).replace('别名:', '').strip()
                alias_name_list.append(alias_name)

    if len(alias_name_list) > 0:
        insert_bangumi_alias_name_data(bangumi_id, alias_name_list)

def insert_bangumi_alias_name_data(bangumi_id, alias_name_list):
    try:
        connection = mysql.connector.connect(**DB_CONFIG)
        cursor = connection.cursor()
        
        # 生成要插入的数据列表
        data_to_insert = [(bangumi_id, alias_name) for alias_name in alias_name_list]
        
        query = """
        INSERT INTO bangumi_alias_name (bangumi_id, alias_name)
        VALUES (%s, %s)
        """
        
        # 使用 executemany 批量插入数据
        cursor.executemany(query, data_to_insert)
        connection.commit()
        
        cursor.close()
        connection.close()
    except Error as e:
        print(f"Error inserting alias data: {e}")

def update_magnet_url(video_id, new_magnet_url):

    try:
        connection = mysql.connector.connect(**DB_CONFIG)
        cursor = connection.cursor()
        """
        更新指定ID的磁力链接
        
        Args:
            video_id: 要更新的记录ID
            new_magnet_url: 新的磁力链接地址
        """
        cursor.execute("""
            UPDATE bangumi_video 
            SET magnet_url = %s 
            WHERE id = %s
        """, (new_magnet_url, video_id))
        
        # 提交事务
        connection.commit()
        
        cursor.close()
        connection.close()
    
    except Error as e:
        print(f"Error update magnet url: {e}")

# def request_get(url):
#     """发送GET请求并返回解析后的JSON数据"""
#     # url = f"https://anidb.net/perl-bin/animedb.pl?show=json&action=search&type=anime&query={quote(query)}"
#     headers = {
#         'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/58.0.3029.110 Safari/537.3',
#         'Referer': 'https://anidb.net/',
#         'Content-type': 'application/json',
#     }
#     try:
#         response = requests.get(url,headers=headers)
#         # response.raise_for_status()
#         return response
#     except requests.exceptions.RequestException as e:
#         print(f"Error fetching data: {e}")
#         return None
#     except ValueError as e:
#         print(f"Error parsing JSON: {e}")
#         return None

# def parse_anidb_response(data):
#     """解析JSON响应并提取第一个元素的link值"""
#     if data and len(data) > 0:
#         first_element = data[0]
#         link = first_element.get('link')
#         return link
#     else:
#         print("No results found.")
#         return None

def collect_base_data(series_id):
    soup = fetch_page(BASE_URL)
    archive_sections = extract_archive_sections(soup)
    futures = []

    with concurrent.futures.ThreadPoolExecutor(max_workers=32) as executor:
        for section in archive_sections:
            links = extract_links(section, BASE_URL)
            for full_url in links:
                year , season = extract_year_and_season(full_url)
                if year is None or season is None:
                    continue
                subpage_soup = fetch_page(full_url)
                extract_bangumi_details(executor,futures,subpage_soup ,series_id, year , season)
                print(f"Link: {full_url}")

        for future in concurrent.futures.as_completed(futures):
            try:
                future.result()
            except Exception as e:
                print(f"Error in thread: {e}")

def collect_bangumi_alias_name():
    results = search_bangumi_extra_url()
    futures = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=32) as executor:
        for result in results:
            id, bangumi_extra_url = result
            print(f"ID: {id}, Bangumi Extra URL: {bangumi_extra_url}")
            futures.append(executor.submit(extract_bangumi_alias_name,id,bangumi_extra_url))
        # for section in archive_sections:
        #     links = extract_links(section, BASE_URL)
        #     for full_url in links:
        #         year , season = extract_year_and_season(full_url)
        #         subpage_soup = fetch_page(full_url)
        #         extract_bangumi_details(executor,futures,subpage_soup , year , season)
        #         print(f"Link: {full_url}")

        for future in concurrent.futures.as_completed(futures):
            try:
                future.result()
            except Exception as e:
                print(f"Error in thread: {e}")

def extract_bangumi_megnet_url(result):
    id, chinese_title , episode , episode_from_bangumi = result

def collect_bangumi_megnet_url():
    results = search_pending_video()
    futures = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=32) as executor:
        for result in results:
            futures.append(executor.submit(extract_bangumi_megnet_url,result))
        
        for future in concurrent.futures.as_completed(futures):
            try:
                future.result()
            except Exception as e:
                print(f"Error in thread: {e}")

def search_all_bangumi_data():
    try:
        with mysql.connector.connect(**DB_CONFIG) as connection:
            with connection.cursor() as cursor:
                query = """
                select id , bangumi_title from  bangumi_main t1;
                """
                cursor.execute(query)
                result = cursor.fetchall()
                return result
    except Error as e:
        print(f"Error search bangumi_data")

def search_episode_data(bangumi_id):
    try:
        with mysql.connector.connect(**DB_CONFIG) as connection:
            with connection.cursor() as cursor:
                query = """
                select id , episode from bangumi_video 
                where bangumi_id = %s;
                """
                cursor.execute(query, (bangumi_id,))
                result = cursor.fetchall()
                return result
    except Error as e:
        print(f"Error search episode_data {bangumi_id}")

def search_alias_name(bangumi_id):
    try:
        with mysql.connector.connect(**DB_CONFIG) as connection:
            with connection.cursor() as cursor:
                query = """
                SELECT alias_name FROM bangumi_alias_name
                WHERE bangumi_id = %s
                """
                cursor.execute(query, (bangumi_id,))
                result = cursor.fetchall()
                return result
    except Error as e:
        print(f"Error search alias_name {bangumi_id}")
    return

def query_megnet_link():

    results = search_all_bangumi_data()
    futures = []

    with concurrent.futures.ThreadPoolExecutor(max_workers=32) as executor:
        for item in results:
            id , bangumi_title = item

            futures.append(executor.submit(query_megnet_link,id , bangumi_title))
            # links = extract_links(section, BASE_URL)
            # for full_url in links:
            #     year , season = extract_year_and_season(full_url)
            #     subpage_soup = fetch_page(full_url)
            #     extract_bangumi_details(executor,futures,subpage_soup , year , season)
            #     print(f"Link: {full_url}")

        for future in concurrent.futures.as_completed(futures):
            try:
                future.result()
            except Exception as e:
                print(f"Error in thread: {e}")
    return

def query_megnet_link(id , bangumi_title):
    episodes = search_episode_data(id)
    alias_list = search_alias_name(id)

    bangumi_name_list = [bangumi_title]
    for alias in alias_list:
        bangumi_name_list.append(alias)

    for episode in episodes:
        video_id , episode_number = episode
        for compress_group in COMPRESS_GROUP_LIST:
            for bangumi_name in bangumi_name_list:
                url = compose_magnet_list_url(compress_group,bangumi_name,episode_number)
                soup = fetch_page(url)
                print(soup)
        # for alias in alias_list:
        #     alias_id , alias_name = alias
        #     if alias_name == bangumi_title:
        #         print(f"ID: {id}, Bangumi Title: {bangumi_title}")
        #         print(f"Episode ID: {episode_id}, Episode Number: {episode_number}")
        #         print()
    return

def compose_magnet_list_url(compress_group_name,bangumi_name,episode_number):
    query = quote(f"[{compress_group_name}] {bangumi_name} {episode_number}") 
    return f"{MEGNET_RESOURCE_URL}{query}"

def is_qbittorrent_running():
    """
    检查 qbittorrent 进程是否在运行
    返回: (bool, str) - (是否运行, 进程信息)
    """
    for proc in psutil.process_iter(['pid', 'name', 'cmdline']):
        try:
            # 检查进程名或命令行中包含 qbittorrent
            proc_name = proc.info['name'] or ''
            cmdline = ' '.join(proc.info['cmdline'] or [])
            
            if 'qbittorrent' in proc_name.lower() or 'qbittorrent' in cmdline.lower():
                return True
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    
    return False

def start_qbittorrent_desktop():
    """启动 qBittorrent 桌面版"""
    if is_qbittorrent_running() == False:
        try:
            # 启动 qBittorrent（桌面版）
            process = subprocess.Popen(
                ['qbittorrent'],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE
            )
            print("✅ qBittorrent 桌面版已启动")
            return process
        except FileNotFoundError:
            print("❌ 找不到 qbittorrent 命令，请确认已安装")
            return None

def add_megnet_task(hash):
    megnet_link = f"magnet:?xt=urn:btih:{hash}"
    print(megnet_link)
    try:
        with qbt_client:
            result = qbt_client.torrents_add(
                urls=megnet_link,
                download_path="~/Donwloads/",
                # is_paused=True,                    # 1. 先以暂停状态添加
                stop_condition="MetadataReceived"   # 2. 获取到元数据后停止
            )

            if result == "Ok.":
                print("任务已添加成功")
            else:
                print("任务添加失败")
    except Exception as e:
        print(e)

def delete_megnet_task(hash):
    try:
        with qbt_client:
            qbt_client.torrents_delete(torrent_hashes=hash)
            print("任务已删除")
    except Exception as e:
        print(e)

def check_megnet_metadata_downloaded(hash):
    result = qbt_client.torrents_properties(hash)
    if result.total_size > 0:
        print(f"{hash}:元数据已经下载完成")
    else:
        print(f"{hash}:元数据下载失败")

def extract_anime_series(anime):
    title , bangumi_tv_url , episode_type = anime


def extract_group_series(list):
    for item in list:
        extract_anime_series(item)

def sort_and_classify_series(series_id):
    #整理分类系列表
    result = search_no_series_data(series_id)
    print(len(result))

    grouped_list = []
    
    for key, group in groupby(result, key=lambda x: x[0][0]):
        # 将当前分组的迭代器转换为列表
        current_group = list(group)
        grouped_list.append(current_group)

    futures = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=32) as executor:
        for grouped_item in grouped_list:
            futures.append(executor.submit(extract_group_series, grouped_item))

        for future in concurrent.futures.as_completed(futures):
            try:
                future.result()
            except Exception as e:
                print(f"Error in thread: {e}")

def update_anime_statue(id,status):
    try:
        connection = mysql.connector.connect(**DB_CONFIG)
        cursor = connection.cursor()

        cursor.execute("""
            UPDATE anime_main 
            SET status = %s 
            WHERE id = %s
        """, (status, id))
        
        # 提交事务
        connection.commit()
        
        cursor.close()
        connection.close()
        print(f"Update Complete: {id} : {status}")
    except Error as e:
        print(f"Error update anime statue: {id} : {e}")

def extract_anime_status(item):
    id , title , bangumi_tv_url , episode_type = item
    if episode_type == AnimeEpisodeType.MOVIE.value:
        update_anime_statue(id,AnimeStatus.Finished_Airing.value)
    else:
        soup = fetch_bagumi_tv_page(bangumi_tv_url)
        prg_list = soup.select_one('ul.prg_list')
        if prg_list:
            a_element = prg_list.find('a', class_='epBtnNA')
            if a_element:
                update_anime_statue(id,AnimeStatus.Currently_Airing.value)
            else:
                li_count = len(prg_list.find_all('li', recursive=False))
                if (li_count >= 100):
                    prev_a = prg_list.find_previous_sibling('a')
                    if prev_a:
                        href = prev_a['href']
                        subject_soup = fetch_page(f'https://bangumi.tv{href}')
                        na = subject_soup.select_one('span.NA')
                        if na:
                            update_anime_statue(id,AnimeStatus.Currently_Airing.value)
                        else:
                            update_anime_statue(id,AnimeStatus.Finished_Airing.value)
                else:
                    update_anime_statue(id,AnimeStatus.Finished_Airing.value)


def collect_anime_status():
    list = search_anime_not_finished()
    futures = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=32) as executor:
        for item in list:
            futures.append(executor.submit(extract_anime_status, item))

        for future in concurrent.futures.as_completed(futures):
            try:
                future.result()
            except Exception as e:
                print(f"Error in thread: {e}")

def open_proxy():
    # 打开代理
    os.environ['http_proxy'] = '127.0.0.1:7890'
    os.environ['https_proxy'] = '127.0.0.1:7890'

def close_proxy():
    # 关闭代理
    os.environ['http_proxy'] = ''
    os.environ['https_proxy'] = ''

# 编写一个方法,输入参数url，返回soup
# 功能：打开url地址获取soup。添加headers，防止被反爬虫，重复尝试3次。失败后返回None
def get_soup(url):
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/58.0.3029.110 Safari/537.3'
    }
    for i in range(3):
        try:
            response = requests.get(url, headers=headers)
            response.raise_for_status()  # 如果响应状态码不是200，会抛出异常
            soup = BeautifulSoup(response.text, 'html.parser')
            return soup
        except Exception as e:
            print(f"Attempt {i+1} failed: {e}")
            if i < 2:
                time.sleep(1)  # 等待1秒后重试
            else:
                print("All attempts failed. Returning None.")
                return None

def collect_anime_megnet_url(anime):
    id , anime_title = anime
    quote_title = quote(anime_title)
    for compress_group in COMPRESS_GROUP_LIST:
        resource_url = f"{MEGNET_RESOURCE_URL}{quote(compress_group)}+{quote_title}&s=size&o=desc"
        soup = fetch_page(resource_url)
        tbody = soup.find('tbody') if soup is not None else None
        # 查找tbody 查看tr的条数
        if tbody is not None:
            tr_list = tbody.find_all('tr')
            tr_count = len(tr_list)
            if tr_count > 0:
                a_list = tr_list[0].find_all('a')
                for a in a_list:
                    href = a['href']
                    if href is not None and href.startswith("magnet:"):
                        update_anime_magnet(id,href)
                        print(href)
                break
        time.sleep(1)
            
# 从磁力资源网站站，获取已完结动漫的磁力资源
def collect_finished_anime_megnet_url():
    anime_list = search_anime_finished()

    for anime in anime_list:
        id , anime_title = anime
        quote_title = quote(anime_title)
        for compress_group in COMPRESS_GROUP_LIST:
            resource_url = f"{MEGNET_RESOURCE_URL}{quote(compress_group)}+{quote_title}&s=size&o=desc"
            soup = fetch_page(resource_url)
            tbody = soup.find('tbody') if soup is not None else None
            # 查找tbody 查看tr的条数
            if tbody is not None:
                tr_list = tbody.find_all('tr')
                tr_count = len(tr_list)
                if tr_count > 0:
                    a_list = tr_list[0].find_all('a')
                    for a in a_list:
                        href = a['href']
                        if href is not None and href.startswith("magnet:"):
                            #将href字符串根据&分割取第一段
                            magnet_link = href.split('&')[0]
                            print(f"Found magnet link for anime: {anime_title} with Compress Group: {compress_group}")
                            update_anime_magnet(id,magnet_link)
                    break
            print(f"No magnet link found for anime: {anime_title} with Compress Group: {compress_group}")
            time.sleep(10)

    # with concurrent.futures.ThreadPoolExecutor(max_workers=32) as executor:
    #     for anime in anime_list:
    #         futures.append(executor.submit(collect_anime_megnet_url, anime))

    #     for future in concurrent.futures.as_completed(futures):
    #         try:
    #             future.result()
    #         except Exception as e:
    #             print(f"Error in thread: {e}")


def main():

    collect_finished_anime_megnet_url()
    # clear_database_tables()
    # init_database()

    # result = search_anime_series(DEFAULT_SERIES)
    # series_id = 0
    # if result is None:
    #     series_id = insert_anime_series(DEFAULT_SERIES)
    # else:
    #     series_id = result


    # collect_anime_status()
    # collect_base_data(series_id)

    # sort_and_classify_series(series_id)

    # collect_bangumi_alias_name()

    # open_proxy()
    # collect_bangumi_megnet_url()

    # close_proxy()

    # extract_bangumi_alias_name(375,'https://bangumi.tv/subject/489820')
    # soup = fetch_page("https://share.dmhy.org/")
    # print(soup)
    # query_megnet_link(370,"胆大党")echo 

    
    # start_qbittorrent_desktop()

    # time.sleep(1)

    # try:
    #     qbt_client.auth_log_in()
    # except qbittorrentapi.LoginFailed as e:
    #     print(e)

    #这个是无法下载的种子
    # hash = "cebcbf56cb06e8ba22f66713bbd95a6c580de3ee"
    # add_megnet_task(hash)
    # delete_megnet_task(hash)
    # check_megnet_metadata_downloaded(hash)

    #这个是可以下载的种子
    # hash = "bace24dffa23549d16957bd7d6a28a05b8f77570"
    # add_megnet_task(hash)
    # delete_megnet_task(hash)
    # check_megnet_metadata_downloaded(hash)


    # qbt_client.auth_log_out()

    return


if __name__ == "__main__":
    main()

#文件资源检索与对应
#判断是否多季番剧
#判断番剧是否播放完结

# SUPPRESSION_GROUP_LIST = [""]
# RESOURCE_SEARCH_URL = "https://btsow.motorcycles/tags"
# TEXTFIELD_CLASS = "form-control"

# def search_magnet_link(keyword):
#     # 定义搜索URL
#     url = RESOURCE_SEARCH_URL
#     return ""