# 分析12306 获取全国列车数据
本程序介绍了如何从12306网站抓取全国高速列车数据。
(2020年12306大改版，需要采用新的抓取方法，更新中。)

* 开发工具：Visual Studio 2019
* 语言：C#
* 其他Library：Json.NET

## 2026 更新（可用的新抓取方式）
原项目的 Step3 使用的 `train_list.js` 已不再提供“最近 60 天全量车次”，因此按原步骤跑会拿到过期数据。

本仓库新增了一个无需 VS 的脚本：`tools/parse12306.py`，基于当前 12306 页面实际使用的接口：
- 车站列表：`/otn/resources/js/framework/station_name.js`
- 余票/车次查询：`/otn/leftTicket/queryG`（通过访问 `/otn/leftTicket/init` 获取）
- 时刻表：`/otn/czxx/queryByTrainNo`

脚本带本地缓存、限速与 SQLite 落库，支持“尽可能全量”的按城市代表站两两组合抓取（耗时长、强依赖网络与站点策略，请务必控制频率）。

### 快速开始
环境：Python 3.10+（已验证 3.12）

1) 下载/解析车站列表
```bash
python tools/parse12306.py stations --out output/stations.tsv
```

2) 查询某一天某区间（例：北京->上海，2026-02-05）
```bash
python tools/parse12306.py query --date 2026-02-05 --from BJP --to SHH --out output/query_BJP_SHH_2026-02-05.json
```

3) “尽可能全量”抓取（默认抓 200 个城市对、最多 2000 个 unique train_no、拉取 500 个时刻表）
```bash
python tools/parse12306.py crawl --date 2026-02-05
```
建议指定一些大城市作为优先种子，提高命中率：
```bash
python tools/parse12306.py crawl --date 2026-02-05 --seed-city 北京 --seed-city 上海 --seed-city 广州
```

数据默认落在：`output/parse12306.sqlite`，并会写出部分原始 JSON 到 `output/<date>/timetables/`。

## 网页化（Vercel）
如果你想做成网页并部署在 Vercel，建议采用 **VPS 跑后端 API + Vercel 跑前端** 的方式：
- VPS：`server/app.py`（FastAPI）负责请求 12306、缓存、SQLite 落库
- Vercel：`web/`（Next.js）负责查询界面与导出；通过 Vercel 的 server-side proxy 转发到 VPS（不在浏览器暴露 API Key）

部署步骤见：`DEPLOY.md`

## 概述
最近着手做全国高铁的App。  
计划绘制一张全国高铁车站的线路图，可以直接在图上点选，提供多种换乘和搜索方式等等。  
于是问题来了：“如何获取全国高速列车的数据”。  
本程序就是介绍如何从12306网站抓取全国高速列车的数据。项目包含了所有数据抓取和数据解析的C#源代码，以及最终做成的Excel文档。

之前做过全国地铁的App：“地铁通-MetroMan”。  
[iOS下载](https://itunes.apple.com/cn/app/de-tie-tong-metroman/id466351433?mt=8)　　[Android下载](https://play.google.com/store/apps/details?id=com.xinlukou.metroman&hl=zh)  

后续会将地铁App和高铁App全部开源出来。  


## 具体步骤
1. 从12306下载车站信息
2. 解析车站信息
3. 从12306下载车次信息
4. 解析车次信息
5. 根据车次和车站解析时刻表URL
6. 从12306下载时刻表信息
7. 解析时刻表信息
8. 将车站车次和时刻表信息做成Excel易读格式

### 1. 从12306下载车站信息
通过分析12306的网站代码，发现[全国车站信息的URL](https://kyfw.12306.cn/otn/resources/js/framework/station_name.js)

```
https://kyfw.12306.cn/otn/resources/js/framework/station_name.js
```

### 2. 解析车站信息
解析1的数据，输出成以下格式

```
ID  电报码  站名    拼音        首字母  拼音码
0   BOP    北京北  beijingbei  bjb   bjb
```

### 3. 从12306下载车次信息
通过分析12306的网站代码，发现[全国车次信息的URL](https://kyfw.12306.cn/otn/resources/js/query/train_list.js)。这个文件存储了当前60天的所有车次信息，大约有35MB。

```
https://kyfw.12306.cn/otn/resources/js/query/train_list.js
```

### 4. 解析车次信息
解析3的数据，按照日期分割成以下格式。

```
类型  列车编号       车次  起点  终点
D    24000000D10R  D1   北京  沈阳
```
12306将全国列车分成了7类，C-城际高速，D-动车，G-高铁，K-普快，T-特快，Z-直达，O-其他列车。这里我们仅抽取 C-城际高速，D-动车，G-高铁 的数据。

### 5. 根据车次和车站解析时刻表URL
首先Merge所有日期的车次，以车次和列车编号为KEY，去除重复后得到全部车次一览。  
然后根据各车站的电报码，得出下载时刻表用的URL。如下：

```
https://kyfw.12306.cn/otn/czxx/queryByTrainNo?train_no=列车编号&from_station_telecode=出发车站电报码&to_station_telecode=到达车站电报码&depart_date=出发日期
```

#####注意点
a) 部分车次仅在特定日期运营（比如:工作日，周末，节假日等）  
b) 同一车次，在不同日期，运营时刻和停靠车站可能不一样  
c) 同一车次同一列车编号，在不同日期，运营时刻和停靠车站完全一致  

### 6. 从12306下载时刻表信息
根据步骤5中得到的时刻表URL，下载所有时刻表信息。（JSON格式）

### 7. 解析时刻表信息
解析6的数据，分别输出完整的“车站”，“车次”，“时刻表”成以下CSV格式

```
ID  电报码  站名    拼音        首字母  拼音码
0   BOP    北京北  beijingbei  bjb   bjb
```

```
车次   起点   终点 出发时间  到达时间 类别  服务
C1002 延吉西 长春  5：47    8：04   动车  2
```

```
车次   站序  站名   到站时间  出发时间  停留时间  是否开通
C1002 1    延吉西  ----    6:20     ----     TRUE
      2    长春    8:25    8:25     ----     TRUE
```

### 8. 将车站车次和时刻表信息做成Excel易读格式
由于步骤7的数据已经是CSV格式，可以直接粘贴到Excel里面。
步骤1--步骤7的中间文件没有放到项目文件夹里面。
步骤8的Excel文件可以在项目文件夹中找到。“全国高速列车时刻表_20160310.xlsx”

## 其他
2016年我发现一款航班追踪的App：[Flightradar24](https://apps.apple.com/cn/app/id382233851)

## 祝你好运
玩得开心，也请记得给我反馈。如果您发现了什么 bug (这简直是必然的)，请直接指出，如果还能附带一个 pull request 修正的话，那真的感激万分！

欢迎加颗星星或者 follow 我一下以示支持，这将对我和我的项目的发展提供不可估量的帮助。再次感谢。

E-Mail : metromancn@gmail.com

## 许可
MIT License
