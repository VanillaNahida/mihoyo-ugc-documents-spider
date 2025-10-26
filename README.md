# 米哈游UGC文档网站爬虫

一个专业、高效且合规的网页爬取方案，专门用于系统性获取米哈游UGC文档网站的内容，包括综合指南和教程板块。

## 功能特性

### 1. 站点地图解析
- 自动从提供的站点地图链接中提取所有相关页面的索引信息
- 实现页面编号与实际网页链接的自动关联
- 建立索引信息缓存机制，避免重复解析站点地图

### 2. 内容爬取与提取
- 结构化的内容提取策略，完整获取页面内容
- 保留原始段落结构和格式信息
- 提取图片链接、描述、尺寸信息及原始URL
- 支持各类HTML元素转换为标准Markdown格式

### 3. 断点续爬功能
- 爬取进度持久化存储，记录已成功爬取的页面信息
- 支持增量爬取，仅获取上次爬取后更新或新增的内容
- 完善的爬取状态标记系统（待爬取、爬取中、已完成、失败）

### 4. 合规性与反爬措施
- robots协议自动检测与解析，严格遵守网站爬虫规则
- 可配置的请求间隔，默认不低于2秒
- 随机User-Agent池，模拟不同浏览器访问
- 请求超时处理和自动重试机制（最多3次）

### 5. 结果存储与格式化
- 标准化的Markdown格式文件输出
- 包含完整元数据：页面标题、原始URL、爬取时间、内容摘要
- 合理的文本层级结构，使用适当的Markdown标题格式
- 图片资源自动下载并在Markdown中引用
- 自动生成爬取结果索引文件，建立目录导航

### 6. 错误处理与日志
- 完善的错误捕获与处理机制
- 详细的日志记录系统，包含爬取时间、URL、状态、耗时等信息
- 错误报告机制，记录爬取失败的页面信息

### 7. 性能与可扩展性
- 多线程并发爬取，提高效率的同时避免服务器过载
- 模块化架构设计，各功能组件可独立维护和扩展
- 灵活的配置文件机制，支持用户自定义参数

## 技术栈

- Python 3.x
- Playwright 1.55.0 (用于网页渲染和内容提取)
- python-dotenv (环境变量管理)
- requests (HTTP请求)
- beautifulsoup4 (HTML解析)
- concurrent.futures (并发处理)

## 安装说明

### 1. 创建虚拟环境（可选）

```bash
python -m venv venv
# Windows
venv\Scripts\activate
# Linux/MacOS
source venv/bin/activate
```

### 2. 安装依赖

```bash
pip install -r requirements.txt
playwright install
```

### 3. 配置环境变量

复制 `.env.example` 文件为 `.env`，并根据需要修改配置：

```bash
cp .env.example .env
```

## 使用方法

### 全量爬取

爬取所有页面（综合指南和教程板块）：

```bash
python mihoyo_ugc_spider.py
```

### 增量爬取

只爬取上次未完成或新增的页面：

```bash
python mihoyo_ugc_spider.py --mode incremental
```

### 指定板块爬取

仅爬取综合指南板块：

```bash
python mihoyo_ugc_spider.py --mode knowledge
```

仅爬取教程板块：

```bash
python mihoyo_ugc_spider.py --mode course
```

### 测试单个页面

```bash
python mihoyo_ugc_spider.py --url https://act.mihoyo.com/ys/ugc/tutorial/detail/mh29wpicgvh0
```

### 自定义参数

```bash
# 设置爬取间隔为3秒，工作线程数为4
python mihoyo_ugc_spider.py --delay 3 --workers 4
```

## 输出结构

```
downloads/
├── images/                # 下载的图片资源
│   ├── 页面标题1/         # 按页面组织的图片
│   └── 页面标题2/
├── markdown/              # 生成的Markdown文件
│   ├── knowledge/         # 综合指南板块
│   ├── course/            # 教程板块
│   └── INDEX.md           # 索引文件
└── cache/                 # 缓存文件
```

## 配置说明

环境变量配置项：

- `CRAWL_DELAY`：请求间隔时间（秒），默认为2秒
- `DOWNLOAD_DIR`：下载目录，默认为downloads

## 注意事项

1. 请确保遵守网站的robots.txt规则
2. 不要设置过短的请求间隔，避免对服务器造成过大压力
3. 对于大量数据的爬取，建议使用断点续爬功能
4. 第一次运行会自动下载必要的浏览器组件

## 错误处理

如果遇到爬取失败的页面，系统会：
1. 自动重试最多3次
2. 记录失败原因到进度文件
3. 失败信息会显示在最终的统计报告中

## 性能优化建议

1. 根据目标服务器的负载情况，适当调整并发工作线程数
2. 对于大量页面的爬取，建议在非高峰期执行
3. 定期清理缓存目录，避免占用过多磁盘空间

## 许可证

MIT