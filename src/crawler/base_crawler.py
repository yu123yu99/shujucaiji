from abc import ABC, abstractmethod
from typing import List

class BaseCrawler(ABC):
    """
    爬虫基类，定义爬虫的标准接口。
    符合开闭原则（OCP），可以通过继承此类扩展针对特定网站的爬虫。
    """
    
    @abstractmethod
    def crawl(self, url: str, save_dir: str) -> List[str]:
        """
        爬取指定URL中的数据并保存。
        
        Args:
            url (str): 目标网页URL。
            save_dir (str): 爬取数据的保存目录。
            
        Returns:
            List[str]: 保存到本地的文件路径列表。
        """
        pass
