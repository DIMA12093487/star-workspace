"""Public page availability checks; a contact-form captcha is not a WAF page."""
import re
from html.parser import HTMLParser
class PageContent(HTMLParser):
 def __init__(self):
  super().__init__(convert_charrefs=True);self.hidden=[];self.form_depth=0;self.title_depth=0;self.titles=[];self.visible=[];self.outside=[];self.challenge_widget=False
 def handle_starttag(self,tag,attrs):
  values=dict(attrs)
  if tag=='title':self.title_depth+=1
  if tag in ('script','style','head','template'):self.hidden.append(tag)
  if tag=='form':self.form_depth+=1
  if not self.hidden:
   tokens=(values.get('class','')+' '+values.get('id','')).lower().split()
   if any(t in ('smartcaptcha','captcha-container','showcaptcha') for t in tokens):self.challenge_widget=True
 def handle_endtag(self,tag):
  if tag=='title':self.title_depth=max(0,self.title_depth-1)
  if tag=='form':self.form_depth=max(0,self.form_depth-1)
  if self.hidden and tag==self.hidden[-1]:self.hidden.pop()
 def handle_data(self,data):
  if self.title_depth:self.titles.append(data)
  if not self.hidden:
   self.visible.append(data)
   if not self.form_depth:self.outside.append(data)
def assert_public_page(text,blocked_type):
 if not re.search(r'showcaptcha|smartcaptcha|captcha-container|подтвердите, что вы не робот|access denied',text,re.I):return
 parser=PageContent();parser.feed(text);parser.close()
 title=' '.join(parser.titles).strip();visible=' '.join(parser.visible);outside=' '.join(parser.outside).strip()
 explicit=bool(re.search(r'подтвердите,?\s+что\s+вы\s+не\s+робот',visible,re.I) or re.search(r'access\s+denied|captcha|проверка.*(?:безопасност|робот)',title,re.I))
 # Exact known challenge widgets in a bare challenge document remain blocked.
 # Merely linking a widget script, or a prefixed CSS class on a normal contact
 # form, does not establish that access to the actual public content was denied.
 bare_widget=parser.challenge_widget and len(re.sub(r'\s+',' ',outside))<150
 bare_marker=len(re.sub(r'\s+',' ',visible).strip())<80 and bool(re.search(r'showcaptcha|access\s+denied',visible,re.I))
 if explicit or bare_widget or bare_marker:
  raise blocked_type('Публичная страница заблокирована/капча (включая HTTP 200)')
