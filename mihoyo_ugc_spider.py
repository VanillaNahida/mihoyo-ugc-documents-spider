import os
import re
import time
import json
import random
import logging
import hashlib
import requests
import argparse
import threading
import concurrent.futures
from typing import Set, Dict, List, Optional, Tuple, Any
from pathlib import Path
from datetime import datetime
from dotenv import load_dotenv
from playwright.sync_api import sync_playwright, Page, TimeoutError as PlaywrightTimeoutError

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler("spider.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger('mihoyo_ugc_spider')

# User-Agent池，用于模拟不同浏览器
USER_AGENT_POOL = [
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36',
    'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.1 Safari/605.1.15',
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:119.0) Gecko/20100101 Firefox/119.0',
    'Mozilla/5.0 (iPhone; CPU iPhone OS 17_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.1 Mobile/15E148 Safari/604.1',
    'Mozilla/5.0 (Linux; Android 13; SM-G998B) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Mobile Safari/537.36'
]

# 爬取状态枚举
class CrawlStatus:
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"

class SiteMapParser:
    """站点地图解析器"""
    def __init__(self, cache_dir: str = "cache"):
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(exist_ok=True)
        self.cache_expiry = 3600  # 缓存过期时间（秒）
    
    def get_cache_path(self, url: str) -> Path:
        """生成缓存文件路径"""
        url_hash = hashlib.md5(url.encode()).hexdigest()
        return self.cache_dir / f"sitemap_{url_hash}.json"
    
    def is_cache_valid(self, cache_path: Path) -> bool:
        """检查缓存是否有效"""
        if not cache_path.exists():
            return False
        
        # 检查缓存是否过期
        cache_time = cache_path.stat().st_mtime
        current_time = time.time()
        return (current_time - cache_time) < self.cache_expiry
    
    def load_from_cache(self, cache_path: Path) -> Optional[Dict]:
        """从缓存加载站点地图数据"""
        if self.is_cache_valid(cache_path):
            try:
                with open(cache_path, 'r', encoding='utf-8') as f:
                    return json.load(f)
            except Exception as e:
                logger.error(f"加载缓存失败: {str(e)}")
        return None
    
    def save_to_cache(self, cache_path: Path, data: Dict) -> None:
        """保存站点地图数据到缓存"""
        try:
            with open(cache_path, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.error(f"保存缓存失败: {str(e)}")
    
    def parse_sitemap(self, url: Optional[str], retries: int = 3) -> Optional[Dict]:
        """解析站点地图URL，返回JSON数据"""
        if not url:
            return None
            
        cache_path = self.get_cache_path(url)
        
        # 尝试从缓存加载
        cached_data = self.load_from_cache(cache_path)
        if cached_data:
            logger.info(f"从缓存加载站点地图: {url}")
            # 添加调试信息
            logger.debug(f"缓存数据类型: {type(cached_data)}")
            if isinstance(cached_data, dict):
                logger.debug(f"缓存数据键: {list(cached_data.keys())}")
            return cached_data
        
        # 从网络获取
        for attempt in range(retries):
            try:
                headers = {
                    'User-Agent': random.choice(USER_AGENT_POOL),
                    'Accept': 'application/json, text/plain, */*',
                    'Accept-Language': 'zh-CN,zh;q=0.9',
                }
                
                response = requests.get(url, headers=headers, timeout=30)
                response.raise_for_status()
                
                data = response.json()
                
                # 保存到缓存
                self.save_to_cache(cache_path, data)
                logger.info(f"成功解析站点地图: {url}")
                # 添加调试信息
                logger.debug(f"下载数据类型: {type(data)}")
                if isinstance(data, dict):
                    logger.debug(f"下载数据键: {list(data.keys())}")
                return data
                
            except Exception as e:
                logger.error(f"解析站点地图失败 (尝试 {attempt + 1}/{retries}): {str(e)}")
                if attempt < retries - 1:
                    time.sleep(2 ** attempt)  # 指数退避
        
        return None
    
    def extract_page_indices(self, sitemap_data: Dict) -> List[str]:
        """从站点地图数据中提取页面索引"""
        indices = []
        
        logger.debug(f"开始提取页面索引，数据类型: {type(sitemap_data)}")
        
        # 米哈游的站点地图结构是一个字典，其中键就是页面ID
        if isinstance(sitemap_data, dict):
            # 直接返回字典的键作为页面ID列表
            indices = list(sitemap_data.keys())
            logger.info(f"从站点地图字典中直接提取页面ID，共 {len(indices)} 个")
            
            # 日志输出前10个ID作为示例
            if indices:
                logger.debug(f"前10个页面ID示例: {indices[:10]}")
        
        logger.info(f"成功提取到 {len(indices)} 个页面索引")
        return indices

class ProgressManager:
    """爬取进度管理器"""
    def __init__(self, progress_file: str = "crawl_progress.json"):
        self.progress_file = Path(progress_file)
        self.lock = threading.RLock()  # 使用可重入锁保护文件访问
        self.progress = self.load_progress()
    
    def load_progress(self) -> Dict[str, Dict]:
        """加载爬取进度"""
        if self.progress_file.exists():
            try:
                with open(self.progress_file, 'r', encoding='utf-8') as f:
                    return json.load(f)
            except Exception as e:
                logger.error(f"加载进度文件失败: {str(e)}")
        return {}
    
    def save_progress(self) -> None:
        """保存爬取进度"""
        try:
            with self.lock:
                with open(self.progress_file, 'w', encoding='utf-8') as f:
                    json.dump(self.progress, f, ensure_ascii=False, indent=2)
            logger.debug("进度已保存")
        except Exception as e:
            logger.error(f"保存进度文件失败: {str(e)}")
    
    def get_page_status(self, url: str) -> Optional[str]:
        """获取页面的爬取状态"""
        with self.lock:
            return self.progress.get(url, {}).get('status')
    
    def update_page_status(self, url: str, status: str, metadata: Optional[Dict] = None) -> None:
        """更新页面的爬取状态"""
        with self.lock:
            if url not in self.progress:
                self.progress[url] = {}
            
            self.progress[url]['status'] = status
            self.progress[url]['updated_at'] = datetime.now().isoformat()
            
            if metadata:
                self.progress[url].update(metadata)
            
            # 如果状态为已完成，记录完成时间
            if status == CrawlStatus.COMPLETED:
                self.progress[url]['completed_at'] = datetime.now().isoformat()
            # 如果状态为失败，记录失败次数
            elif status == CrawlStatus.FAILED:
                self.progress[url]['fail_count'] = self.progress[url].get('fail_count', 0) + 1
    
    def get_pending_pages(self) -> List[str]:
        """获取待爬取的页面"""
        with self.lock:
            return [url for url, info in self.progress.items() 
                    if info.get('status') == CrawlStatus.PENDING or 
                    (info.get('status') == CrawlStatus.FAILED and 
                     info.get('fail_count', 0) < 3)]
    
    def get_completed_pages_count(self) -> int:
        """获取已完成的页面数量"""
        with self.lock:
            return sum(1 for info in self.progress.values() 
                      if info.get('status') == CrawlStatus.COMPLETED)

class RobotsChecker:
    """Robots协议检查器"""
    def __init__(self, base_url: str):
        self.base_url = base_url
        self.robots_url = f"{base_url}/robots.txt"
        self.allowed_paths = []
        self.disallowed_paths = []
        self.crawl_delay = 2  # 默认爬取延迟
        self.parse_robots()
    
    def parse_robots(self) -> None:
        """解析robots.txt文件"""
        try:
            response = requests.get(self.robots_url, timeout=10)
            if response.status_code == 200:
                content = response.text
                user_agent = None
                
                for line in content.split('\n'):
                    line = line.strip()
                    
                    # 处理User-Agent行
                    if line.lower().startswith('user-agent:'):
                        agent = line.split(':', 1)[1].strip()
                        user_agent = agent if agent != '*' else None
                    
                    # 处理Allow行
                    elif line.lower().startswith('allow:') and user_agent is None:
                        path = line.split(':', 1)[1].strip()
                        self.allowed_paths.append(path)
                    
                    # 处理Disallow行
                    elif line.lower().startswith('disallow:') and user_agent is None:
                        path = line.split(':', 1)[1].strip()
                        self.disallowed_paths.append(path)
                    
                    # 处理Crawl-delay行
                    elif line.lower().startswith('crawl-delay:') and user_agent is None:
                        try:
                            delay = float(line.split(':', 1)[1].strip())
                            self.crawl_delay = max(self.crawl_delay, delay)
                        except ValueError:
                            pass
                
                logger.info(f"已解析robots.txt，爬取延迟设置为: {self.crawl_delay}秒")
            else:
                logger.warning(f"未找到robots.txt文件，使用默认设置")
                
        except Exception as e:
            logger.error(f"解析robots.txt失败: {str(e)}")
    
    def is_allowed(self, url: str) -> bool:
        """检查URL是否允许爬取"""
        # 如果URL不以基础URL开头，则不允许
        if not url.startswith(self.base_url):
            return False
        
        # 提取路径部分
        path = url[len(self.base_url):]
        if not path.startswith('/'):
            path = '/' + path
        
        # 检查是否在禁止列表中
        for disallowed in self.disallowed_paths:
            if path.startswith(disallowed):
                return False
        
        # 检查是否在允许列表中（如果有允许列表）
        if self.allowed_paths:
            for allowed in self.allowed_paths:
                if path.startswith(allowed):
                    return True
            return False
        
        return True

class MihoyoUGCSpider:
    """米哈游UGC文档网站爬虫"""
    def __init__(self, config: Optional[Dict] = None):
        # 加载环境变量
        load_dotenv()
        
        # 配置参数
        self.config = {
            'base_url': 'https://act.mihoyo.com/ys/ugc',
            'knowledge_sitemap': 'https://act-webstatic.mihoyo.com/ugc-tutorial/knowledge/cn/zh-cn/textMap.json?game_biz=hk4eugc_cn&lang=zh-cn',
            'course_sitemap': 'https://act-webstatic.mihoyo.com/ugc-tutorial/course/cn/zh-cn/textMap.json?game_biz=hk4eugc_cn&lang=zh-cn',
            'knowledge_base_url': 'https://act.mihoyo.com/ys/ugc/tutorial/detail/',
            'course_base_url': 'https://act.mihoyo.com/ys/ugc/tutorial/course/detail/',
            'crawl_delay': float(os.getenv('CRAWL_DELAY', 2)),
            'max_retries': 3,
            'concurrent_workers': 2,  # 并发工作线程数
            'download_dir': os.getenv('DOWNLOAD_DIR', 'downloads'),
            'user_agent_pool': USER_AGENT_POOL
        }
        
        # 更新配置
        if config:
            self.config.update(config)
        
        # 初始化组件
        self.sitemap_parser = SiteMapParser()
        self.progress_manager = ProgressManager()
        self.robots_checker = RobotsChecker(self.config['base_url'])
        
        # 调整爬取延迟以符合robots协议
        self.config['crawl_delay'] = max(self.config['crawl_delay'], self.robots_checker.crawl_delay)
        
        # 创建下载目录
        self.download_path = Path(self.config['download_dir'])
        self.images_path = self.download_path / 'images'
        self.markdown_path = self.download_path / 'markdown'
        self.cache_path = self.download_path / 'cache'
        
        # 创建必要的目录
        os.makedirs(self.images_path, exist_ok=True)
        os.makedirs(self.markdown_path, exist_ok=True)
        os.makedirs(self.cache_path, exist_ok=True)
        
        logger.info(f"爬虫初始化完成，基础URL: {self.config['base_url']}")
        logger.info(f"爬取延迟设置为: {self.config['crawl_delay']}秒")
    
    def sanitize_filename(self, filename: str) -> str:
        """清理文件名，移除或替换无效字符"""
        # 移除或替换Windows文件名中不允许的字符
        invalid_chars = '<>"/\\|?*'
        for char in invalid_chars:
            filename = filename.replace(char, '_')
        
        # 移除控制字符
        filename = re.sub(r'[\x00-\x1f\x7f]', '', filename)
        
        # 截断过长的文件名
        max_length = 200
        if len(filename) > max_length:
            filename = filename[:max_length]
        
        return filename.strip() or 'untitled'
    
    def generate_page_url(self, page_id: str, page_type: str = 'knowledge') -> str:
        """根据页面ID生成完整URL"""
        if page_type == 'knowledge':
            return f"{self.config['knowledge_base_url']}{page_id}"
        elif page_type == 'course':
            return f"{self.config['course_base_url']}{page_id}"
        else:
            raise ValueError(f"未知的页面类型: {page_type}")
    
    def fetch_page_list(self) -> Dict[str, List[str]]:
        """获取所有待爬取的页面列表"""
        pages = {
            'knowledge': [],
            'course': []
        }
        
        # 解析知识板块站点地图
        if self.config['knowledge_sitemap']:
            knowledge_data = self.sitemap_parser.parse_sitemap(self.config['knowledge_sitemap'])
            if knowledge_data:
                knowledge_indices = self.sitemap_parser.extract_page_indices(knowledge_data)
                pages['knowledge'] = [self.generate_page_url(idx, 'knowledge') for idx in knowledge_indices]
                logger.info(f"获取到 {len(pages['knowledge'])} 个知识板块页面")
        
        # 解析课程板块站点地图
        if self.config['course_sitemap']:
            course_data = self.sitemap_parser.parse_sitemap(self.config['course_sitemap'])
            if course_data:
                course_indices = self.sitemap_parser.extract_page_indices(course_data)
                pages['course'] = [self.generate_page_url(idx, 'course') for idx in course_indices]
                logger.info(f"获取到 {len(pages['course'])} 个课程板块页面")
        
        # 更新进度管理器
        all_pages = pages['knowledge'] + pages['course']
        for page_url in all_pages:
            if self.progress_manager.get_page_status(page_url) is None:
                self.progress_manager.update_page_status(page_url, CrawlStatus.PENDING)
        
        self.progress_manager.save_progress()
        logger.info(f"总共获取到 {len(all_pages)} 个页面")
        return pages
    
    def download_image(self, url: str, page_title: str) -> Optional[str]:
        """下载图片并返回本地路径"""
        try:
            # 生成图片文件名
            img_filename = self.sanitize_filename(url.split('/')[-1])
            
            # 确保文件有扩展名
            if '.' not in img_filename:
                # 从URL头部获取内容类型
                response = requests.head(url, timeout=10, 
                                       headers={'User-Agent': random.choice(USER_AGENT_POOL)})
                content_type = response.headers.get('Content-Type', '')
                if 'jpeg' in content_type or 'jpg' in content_type:
                    img_filename += '.jpg'
                elif 'png' in content_type:
                    img_filename += '.png'
                elif 'gif' in content_type:
                    img_filename += '.gif'
                elif 'webp' in content_type:
                    img_filename += '.webp'
                else:
                    img_filename += '.jpg'  # 默认使用jpg
            
            # 创建页面特定的子目录
            page_dir = self.sanitize_filename(page_title)
            specific_img_dir = self.images_path / page_dir
            os.makedirs(specific_img_dir, exist_ok=True)
            
            # 完整的图片保存路径
            img_path = specific_img_dir / img_filename
            
            # 检查是否已存在
            if img_path.exists():
                logger.debug(f"图片已存在，跳过下载: {img_path}")
                return f"../images/{page_dir}/{img_filename}"
            
            # 下载图片（带重试机制）
            for attempt in range(self.config['max_retries']):
                try:
                    headers = {'User-Agent': random.choice(USER_AGENT_POOL)}
                    response = requests.get(url, headers=headers, timeout=30, stream=True)
                    response.raise_for_status()
                    
                    # 保存图片
                    with open(img_path, 'wb') as f:
                        for chunk in response.iter_content(chunk_size=8192):
                            if chunk:
                                f.write(chunk)
                    
                    logger.info(f"图片已下载: {img_path}")
                    return f"../images/{page_dir}/{img_filename}"
                    
                except Exception as e:
                    logger.warning(f"下载图片失败 (尝试 {attempt + 1}/{self.config['max_retries']}): {str(e)}")
                    if attempt < self.config['max_retries'] - 1:
                        time.sleep(2 ** attempt)
            
            return None
            
        except Exception as e:
            logger.error(f"下载图片时发生错误: {str(e)}")
            return None
    
    def extract_content(self, page: Page) -> Dict[str, Any]:
        """从页面中提取结构化内容"""
        try:
            # 获取页面标题
            title = page.title() or "无标题页面"
            logger.info(f"正在处理页面: {title}")
            
            # 获取页面元数据
            metadata = {
                'url': page.url,
                'title': title,
                'crawl_time': datetime.now().isoformat(),
                'content_type': 'article',
                'images': []
            }
            
            # 提取主要内容区域（针对米哈游UGC页面的特定选择器）
            content_selectors = [
                '.article-content',  # 可能的内容容器
                '.content-main',
                '.detail-content',
                '.ugc-content',
                '#main-content',
                'article',
                'main'
            ]
            
            main_content = None
            for selector in content_selectors:
                elements = page.query_selector_all(selector)
                if elements:
                    # 选择文本内容最长的元素作为主要内容
                    main_content = max(elements, key=lambda e: len(e.text_content() or ""))
                    break
            
            # 如果找不到特定的内容区域，使用body
            if not main_content:
                main_content = page.query_selector('body')
            
            # 提取文本内容和格式信息
            markdown_content = ""
            extracted_texts = []
            
            # 使用evaluate方法来获取所有元素的信息，避免直接操作ElementHandle
            if main_content:
                # 获取所有文本元素信息，包括标签名和文本内容
                elements_info = page.evaluate('''
                () => {
                    const elements = document.querySelectorAll('p, h1, h2, h3, h4, h5, h6, ul, ol, blockquote, pre, table, .section, .paragraph');
                    
                    return Array.from(elements).map(el => ({
                        tagName: el.tagName.toLowerCase(),
                        textContent: el.textContent,
                        innerHTML: el.innerHTML
                    }));
                }
                ''')
                
                # 单独处理图片
                images_info = page.evaluate('''
                () => {
                    const images = document.querySelectorAll('img');
                    return Array.from(images).map(img => ({
                        src: img.src,
                        alt: img.alt || '',
                        width: img.width || '',
                        height: img.height || ''
                    }));
                }
                ''')
                
                # 处理文本元素
                for info in elements_info:
                    tag_name = info['tagName']
                    text = info['textContent']
                    
                    # 跳过空元素
                    if not text or text.strip() == '':
                        continue
                    
                    # 根据标签类型转换为Markdown
                    processed_text = self._convert_to_markdown(tag_name, None, text)
                    if processed_text:
                        markdown_content += processed_text + "\n\n"
                        extracted_texts.append(text.strip())
                
                # 处理图片
                for img_info in images_info:
                    if img_info['src']:
                        # 下载图片
                        local_img_path = self.download_image(img_info['src'], title)
                        if local_img_path:
                            # 记录图片信息到元数据
                            img_data = {
                                'url': img_info['src'],
                                'local_path': local_img_path,
                                'alt': img_info['alt'] or '图片',
                                'width': str(img_info['width']),
                                'height': str(img_info['height'])
                            }
                            metadata['images'].append(img_data)
                            
                            # 添加Markdown图片引用
                            markdown_content += f"![{img_info['alt'] or '图片'}]({local_img_path})\n\n"
            
            # 生成内容摘要
            if extracted_texts:
                # 取前100个字符作为摘要
                summary = ' '.join(extracted_texts)
                metadata['summary'] = summary[:100] + ('...' if len(summary) > 100 else '')
            else:
                metadata['summary'] = ""
            
            # 构建完整的Markdown内容，包含元数据
            full_markdown = self._build_markdown_with_metadata(metadata, markdown_content)
            
            return {
                'title': title,
                'content': full_markdown,
                'metadata': metadata
            }
            
        except Exception as e:
            logger.error(f"提取页面内容时出错: {str(e)}")
            return {
                'title': page.title() or "错误页面",
                'content': f"# 提取内容时出错\n\n错误信息: {str(e)}",
                'metadata': {
                    'url': page.url,
                    'title': page.title() or "错误页面",
                    'crawl_time': datetime.now().isoformat(),
                    'error': str(e)
                }
            }
    
    def _process_image(self, img_element: Any, page_title: str, metadata: Dict) -> Optional[str]:
        """处理图片元素"""
        try:
            img_url = img_element.get_attribute('src')
            if not img_url:
                return None
            
            # 确保URL是完整的
            if not img_url.startswith(('http://', 'https://')):
                # 相对URL需要转换为绝对URL
                base_url = self.config['base_url']
                if img_url.startswith('/'):
                    img_url = f"{base_url.split('/')[0]}//{base_url.split('/')[2]}{img_url}"
                else:
                    img_url = f"{base_url}/{img_url}"
            
            # 获取图片属性
            alt_text = img_element.get_attribute('alt') or '图片'
            width = img_element.get_attribute('width') or ''
            height = img_element.get_attribute('height') or ''
            
            # 下载图片
            local_img_path = self.download_image(img_url, page_title)
            if local_img_path:
                # 记录图片信息到元数据
                img_info = {
                    'url': img_url,
                    'local_path': local_img_path,
                    'alt': alt_text,
                    'width': width,
                    'height': height
                }
                metadata['images'].append(img_info)
                
                # 返回Markdown图片引用
                return f"![{alt_text}]({local_img_path})"
        except Exception as e:
            logger.error(f"处理图片时出错: {str(e)}")
        
        return None
    
    def _convert_to_markdown(self, tag_name: str, element: Any, text: str) -> Optional[str]:
        """将HTML元素转换为Markdown格式"""
        # 清理文本
        text = text.strip()
        
        # 根据标签类型转换
        if tag_name == 'h1':
            return f"# {text}"
        elif tag_name == 'h2':
            return f"## {text}"
        elif tag_name == 'h3':
            return f"### {text}"
        elif tag_name == 'h4':
            return f"#### {text}"
        elif tag_name == 'h5':
            return f"##### {text}"
        elif tag_name == 'h6':
            return f"###### {text}"
        elif tag_name == 'p':
            return text
        elif tag_name == 'blockquote':
            # 处理多行引用
            lines = text.split('\n')
            quoted_lines = [f"> {line.strip()}" for line in lines if line.strip()]
            return '\n'.join(quoted_lines)
        elif tag_name == 'pre':
            # 代码块
            code = text
            return f"```\n{code}\n```"
        elif tag_name == 'code':
            # 行内代码
            # 由于无法直接获取父元素，这里简化处理
            return f"`{text}`"
        elif tag_name == 'ul' or tag_name == 'ol':
            # 列表处理
            return f"{text}"  # 将在extract_content中处理列表
        elif tag_name == 'table':
            # 简单表格处理
            return f"{text}"  # 表格内容直接保留
        elif tag_name in ['div', 'section', 'article', 'main']:
            # 容器元素，直接返回文本
            return text if text else None
        
        return None
    
    def _process_list(self, list_element: Any, list_type: str) -> str:
        """处理列表元素"""
        list_items = list_element.query_selector_all('li')
        result = []
        
        for i, item in enumerate(list_items, 1):
            text = item.text_content().strip()
            if text:
                if list_type == 'ul':
                    result.append(f"- {text}")
                else:  # ol
                    result.append(f"{i}. {text}")
        
        return '\n'.join(result)
    
    def _process_table(self, table_element: Any) -> str:
        """简单处理表格元素"""
        try:
            result = []
            
            # 获取表头
            headers = table_element.query_selector_all('th')
            if headers:
                header_texts = [h.text_content().strip() for h in headers]
                result.append('| ' + ' | '.join(header_texts) + ' |')
                # 表头分隔线
                separator = '| ' + ' | '.join(['---' for _ in header_texts]) + ' |'
                result.append(separator)
            
            # 获取表格行
            rows = table_element.query_selector_all('tr')
            for row in rows:
                cells = row.query_selector_all('td')
                if cells:
                    cell_texts = [c.text_content().strip() for c in cells]
                    result.append('| ' + ' | '.join(cell_texts) + ' |')
            
            return '\n'.join(result)
        except Exception as e:
            logger.warning(f"处理表格时出错: {str(e)}")
            return ""
    
    def _build_markdown_with_metadata(self, metadata: Dict, content: str) -> str:
        """构建包含元数据的Markdown内容"""
        # 元数据部分
        meta_lines = [
            "---",
            f"title: \"{metadata.get('title', '').replace('\"', '\\\"')}\"",
            f"url: \"{metadata.get('url', '')}\"",
            f"crawl_time: \"{metadata.get('crawl_time', '')}\"",
            f"summary: \"{metadata.get('summary', '').replace('\"', '\\\"')}\"",
            "---",
            "\n"
        ]
        
        # 主标题
        title_lines = [f"# {metadata.get('title', '无标题')}", "\n"]
        
        # 内容部分
        content_lines = [content]
        
        # 图片列表附录
        if metadata.get('images'):
            image_list_lines = ["\n## 图片资源列表\n"]
            for i, img in enumerate(metadata['images'], 1):
                image_info = f"- [{img.get('alt', '图片')}]({img.get('url', '')})"
                if img.get('width') and img.get('height'):
                    image_info += f" ({img['width']}x{img['height']})"
                image_list_lines.append(image_info)
            
            content_lines.extend(image_list_lines)
        
        return '\n'.join(meta_lines + title_lines + content_lines)
    
    def save_markdown(self, title: str, content: str, metadata: Dict) -> str:
        """保存Markdown内容到文件"""
        try:
            # 生成文件名
            filename = self.sanitize_filename(title)
            if not filename.endswith('.md'):
                filename += '.md'
            
            # 根据页面类型创建子目录
            page_type = 'knowledge' if 'tutorial/detail' in metadata.get('url', '') else 'course'
            type_dir = self.markdown_path / page_type
            os.makedirs(type_dir, exist_ok=True)
            
            # 保存文件
            file_path = type_dir / filename
            
            # 确保不会覆盖已有文件
            counter = 1
            original_path = file_path
            while file_path.exists():
                name, ext = os.path.splitext(original_path)
                file_path = Path(f"{name}_{counter}{ext}")
                counter += 1
            
            with open(file_path, 'w', encoding='utf-8') as f:
                f.write(content)
            
            logger.info(f"Markdown文件已保存: {file_path}")
            return str(file_path)
            
        except Exception as e:
            logger.error(f"保存Markdown文件时出错: {str(e)}")
            raise
    
    def crawl_page(self, url: str, playwright_instance: Any) -> bool:
        """爬取单个页面"""
        # 检查是否允许爬取
        if not self.robots_checker.is_allowed(url):
            logger.warning(f"根据robots.txt，不允许爬取: {url}")
            self.progress_manager.update_page_status(url, CrawlStatus.FAILED, {'reason': 'robots_disallowed'})
            return False
        
        # 标记为爬取中
        self.progress_manager.update_page_status(url, CrawlStatus.IN_PROGRESS)
        
        browser = None
        page = None
        
        try:
            # 启动浏览器（无头模式）
            browser = playwright_instance.chromium.launch(
                headless=True,
                args=[
                    '--disable-gpu',
                    '--no-sandbox',
                    '--disable-setuid-sandbox',
                    '--disable-dev-shm-usage',
                ]
            )
            
            # 创建页面
            page = browser.new_page()
            
            # 设置随机User-Agent
            user_agent = random.choice(self.config['user_agent_pool'])
            page.set_extra_http_headers({'User-Agent': user_agent})
            
            # 设置默认超时
            page.set_default_timeout(60000)  # 60秒
            
            # 访问页面
            logger.info(f"正在访问: {url}")
            page.goto(url, wait_until='networkidle')
            
            # 随机延迟，避免被检测为爬虫
            time.sleep(self.config['crawl_delay'] + random.uniform(0.5, 1.5))
            
            # 提取内容
            content_data = self.extract_content(page)
            
            # 保存为Markdown
            file_path = self.save_markdown(content_data['title'], content_data['content'], content_data['metadata'])
            
            # 更新进度
            self.progress_manager.update_page_status(
                url, 
                CrawlStatus.COMPLETED, 
                {
                    'file_path': file_path,
                    'title': content_data['title'],
                    'image_count': len(content_data['metadata'].get('images', [])),
                    'user_agent': user_agent
                }
            )
            
            logger.info(f"页面爬取成功: {url}")
            return True
            
        except PlaywrightTimeoutError:
            logger.error(f"页面加载超时: {url}")
            self.progress_manager.update_page_status(url, CrawlStatus.FAILED, {'reason': 'timeout'})
            return False
        except Exception as e:
            logger.error(f"爬取页面时出错 {url}: {str(e)}")
            self.progress_manager.update_page_status(url, CrawlStatus.FAILED, {'reason': str(e)})
            return False
        finally:
            # 关闭页面和浏览器
            if page:
                page.close()
            if browser:
                browser.close()
            
            # 保存进度
            self.progress_manager.save_progress()
    
    def create_index_file(self) -> None:
        """创建爬取结果索引文件"""
        try:
            index_path = self.markdown_path / "INDEX.md"
            
            # 收集所有已完成的页面
            completed_pages = []
            for url, info in self.progress_manager.progress.items():
                if info.get('status') == CrawlStatus.COMPLETED:
                    completed_pages.append({
                        'url': url,
                        'title': info.get('title', '未知标题'),
                        'file_path': info.get('file_path', ''),
                        'completed_at': info.get('completed_at', ''),
                        'image_count': info.get('image_count', 0)
                    })
            
            # 按完成时间排序
            completed_pages.sort(key=lambda x: x.get('completed_at', ''), reverse=True)
            
            # 生成索引内容
            index_content = ["# 爬取结果索引\n", "\n"]
            index_content.append(f"**爬取完成时间:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
            index_content.append(f"**总页面数:** {len(completed_pages)}\n")
            index_content.append("\n## 页面列表\n\n")
            
            # 按类型分组
            knowledge_pages = [p for p in completed_pages if 'tutorial/detail' in p['url']]
            course_pages = [p for p in completed_pages if 'tutorial/course/detail' in p['url']]
            
            if knowledge_pages:
                index_content.append("### 综合指南板块\n\n")
                for page in knowledge_pages:
                    # 计算相对路径
                    relative_path = os.path.relpath(page['file_path'], self.markdown_path)
                    index_content.append(f"- [{page['title']}]({relative_path}) ({page['image_count']}张图片)\n")
                index_content.append("\n")
            
            if course_pages:
                index_content.append("### 教程板块\n\n")
                for page in course_pages:
                    relative_path = os.path.relpath(page['file_path'], self.markdown_path)
                    index_content.append(f"- [{page['title']}]({relative_path}) ({page['image_count']}张图片)\n")
                index_content.append("\n")
            
            # 添加统计信息
            index_content.append("## 统计信息\n\n")
            index_content.append(f"- 综合指南板块: {len(knowledge_pages)} 页\n")
            index_content.append(f"- 教程板块: {len(course_pages)} 页\n")
            index_content.append(f"- 失败页面: {sum(1 for info in self.progress_manager.progress.values() if info.get('status') == CrawlStatus.FAILED)}\n")
            index_content.append(f"- 待爬取页面: {sum(1 for info in self.progress_manager.progress.values() if info.get('status') == CrawlStatus.PENDING)}\n")
            
            # 保存索引文件
            with open(index_path, 'w', encoding='utf-8') as f:
                f.write(''.join(index_content))
            
            logger.info(f"索引文件已创建: {index_path}")
            
        except Exception as e:
            logger.error(f"创建索引文件时出错: {str(e)}")
    
    def crawl_course(self) -> None:
        """仅爬取教程板块"""
        self.config['knowledge_sitemap'] = None
        self.run()
    
    def crawl_from_sitemap(self, sitemap_url: str, limit: Optional[int] = None) -> None:
        """从指定的站点地图爬取页面"""
        logger.info(f"开始从站点地图爬取: {sitemap_url}")
        
        # 清空当前的站点地图配置
        self.config['knowledge_sitemap'] = None
        self.config['course_sitemap'] = None
        
        # 设置指定的站点地图URL
        if 'knowledge' in sitemap_url:
            self.config['knowledge_sitemap'] = sitemap_url
        elif 'course' in sitemap_url:
            self.config['course_sitemap'] = sitemap_url
        else:
            # 默认作为知识板块处理
            self.config['knowledge_sitemap'] = sitemap_url
        
        # 设置爬取限制
        if limit is not None:
            setattr(self, 'page_limit', limit)
            logger.info(f"设置爬取限制: {limit}个页面")
        
        # 运行爬虫
        self.run()
    
    def _run_crawling(self, pending_pages):
        """执行爬取操作（单线程方式以保证Playwright兼容性）"""
        success_count = 0
        fail_count = 0
        
        # 单线程逐个爬取页面
        for i, url in enumerate(pending_pages, 1):
            try:
                success = self.crawl_page(url, self.playwright)
                if success:
                    success_count += 1
                else:
                    fail_count += 1
            except Exception as e:
                logger.error(f"爬取页面时发生异常 {url}: {str(e)}")
                fail_count += 1
                # 更新页面状态为失败
                self.progress_manager.update_page_status(url, CrawlStatus.FAILED, {'error': str(e)})
            
            # 打印进度
            logger.info(f"进度: {i}/{len(pending_pages)} 成功: {success_count} 失败: {fail_count}")
            
            # 爬取间隔
            if i < len(pending_pages):  # 最后一个页面不需要等待
                time.sleep(self.config['crawl_delay'])
        
        logger.info("爬取任务完成！")
        logger.info(f"成功: {success_count}, 失败: {fail_count}")
        logger.info(f"总共完成: {self.progress_manager.get_completed_pages_count()} 个页面")
        return success_count, fail_count
        
    def run(self):
        """运行爬虫"""
        logger.info("开始爬取米哈游UGC文档网站...")
        
        # 获取页面列表
        self.fetch_page_list()
        
        # 获取待爬取的页面
        pending_pages = self.progress_manager.get_pending_pages()
        
        # 应用页面数量限制
        if hasattr(self, 'page_limit') and self.page_limit:
            original_count = len(pending_pages)
            pending_pages = pending_pages[:self.page_limit]
            logger.info(f"应用页面限制，从 {original_count} 个页面中选择 {len(pending_pages)} 个进行爬取")
        
        logger.info(f"待爬取页面数量: {len(pending_pages)}")
        
        if not pending_pages:
            logger.info("没有待爬取的页面，任务完成！")
            self.create_index_file()
            return
        
        # 如果没有提供Playwright实例，创建一个
        if not hasattr(self, 'playwright'):
            with sync_playwright() as p:
                self.playwright = p
                self._run_crawling(pending_pages)
                # 在with块内部创建索引文件
                self.create_index_file()
        else:
            # 使用已提供的Playwright实例
            self._run_crawling(pending_pages)
            self.create_index_file()

def main():
    """主函数"""
    parser = argparse.ArgumentParser(description='米哈游UGC文档网站爬虫')
    parser.add_argument('--mode', choices=['full', 'incremental', 'knowledge', 'course'], 
                        default='full', help='爬取模式: full(全量), incremental(增量), knowledge(仅知识), course(仅课程)')
    parser.add_argument('--delay', type=float, help='爬取间隔（秒），覆盖配置中的设置')
    parser.add_argument('--workers', type=int, help='并发工作线程数，覆盖配置中的设置')
    parser.add_argument('--url', help='单个页面URL，用于测试特定页面')
    parser.add_argument('--sitemap', type=str, default=None,
                        help='指定站点地图URL')
    parser.add_argument('--limit', type=int, default=None,
                        help='限制爬取数量')
    
    args = parser.parse_args()
    
    # 创建配置
    config = {}
    if args.delay is not None:
        config['crawl_delay'] = args.delay
    if args.workers is not None:
        config['concurrent_workers'] = args.workers
    
    # 创建爬虫实例
    spider = MihoyoUGCSpider(config)
    
    # 如果指定了单个URL，只爬取该页面
    if args.url:
        with sync_playwright() as p:
            success = spider.crawl_page(args.url, p)
            logger.info(f"单个页面爬取{'成功' if success else '失败'}")
            spider.create_index_file()
        return
    
    # 如果指定了站点地图URL
    if args.sitemap:
        with sync_playwright() as p:
            spider.playwright = p
            spider.crawl_from_sitemap(args.sitemap, limit=args.limit)
        return
    else:
        # 根据模式设置爬取范围
        if args.mode == 'knowledge':
            # 仅爬取知识板块
            spider.config['course_sitemap'] = None
        elif args.mode == 'course':
            # 仅爬取课程板块
            spider.config['knowledge_sitemap'] = None
    # incremental模式使用现有的进度文件
    
    # 如果设置了限制数量，可以在fetch_page_list方法中处理
    if args.limit is not None:
        # 这里可以保存limit值供后续使用
        setattr(spider, 'page_limit', args.limit)
        logger.info(f"限制爬取数量: {args.limit}")
    
    # 运行爬虫
    spider.run()

if __name__ == "__main__":
    main()