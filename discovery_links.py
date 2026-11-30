"""Follow observed public pagination anchors, not invented Yandex parameters."""
from html.parser import HTMLParser
from urllib.parse import urljoin,urlparse,urlunparse,parse_qs
import re

class _Links(HTMLParser):
 def __init__(self):
  super().__init__(convert_charrefs=True);self.links=[];self.ignored=[];self.active=None
 def handle_starttag(self,tag,attrs):
  if tag in ('script','style','head','template'):self.ignored.append(tag)
  if self.ignored:return
  if tag=='a':self.active=[dict(attrs),[]]
 def handle_data(self,text):
  if not self.ignored and self.active is not None:self.active[1].append(text)
 def handle_endtag(self,tag):
  if self.ignored:
   if tag==self.ignored[-1]:self.ignored.pop()
   return
  if tag=='a' and self.active is not None:self.links.append((self.active[0],''.join(self.active[1]).strip()));self.active=None

def observed_pagination(text,source_url,limit=20):
 if type(limit) is not int or limit<1 or not isinstance(text,str):return []
 try:
  base=urlparse(source_url)
  if base.scheme!='https' or base.hostname not in ('yandex.ru','www.yandex.ru') or base.username or base.password or base.port not in (None,443) or '/search/' not in base.path:return []
  parser=_Links();parser.feed(text);parser.close();result=[]
  for attrs,label in parser.links:
   href=attrs.get('href') or ''
   if not href or href.startswith('#') or re.search(r'[\x00-\x20\x7f\\]',href):continue
   u=urlparse(urljoin(source_url,href))
   if u.scheme!='https' or u.hostname!=base.hostname or u.username or u.password or u.port not in (None,443) or u.path!=base.path:continue
   query=parse_qs(u.query,keep_blank_values=True)
   if set(query)-{'page','ll','sll','z'} or len(query.get('page',[]))!=1:continue
   page=query['page'][0]
   if not re.fullmatch('[0-9]{1,5}',page) or not 2<=int(page)<=10000:continue
   if not (label.isdigit() and int(label)==int(page) or 'next' in attrs.get('rel','').lower().split()):continue
   url=urlunparse(u._replace(fragment=''))
   if url not in result:result.append(url)
   if len(result)>=min(limit,20):break
  return result
 except (TypeError,ValueError):return []
