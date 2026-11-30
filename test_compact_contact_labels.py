import unittest
from social_contact_enrichment import extract_public_social_contacts,enrich_public_social_contacts

SOURCE='https://vk.com/apteka36i6'
DESCRIPTION='''<div class="group_description">Добро пожаловать! Мы продаём качественные товары.
№6062828365
💬 Любые вопросы, связанные с оформлением и исполнением заказа, вы можете задать по телефону:

<a href="tel:84957976336">8 495 797 6 336</a> в Москве и Московской области

<a href="tel:88007003660">8 800 700 3 660</a> в Санкт-Петербурге и Ленинградской области.

Круглосуточный прием вопросов, претензий, предложений ведется по адресу:
<a href="mailto:feedback@366.ru">feedback@366.ru</a></div>'''

class CompactContactLabels(unittest.TestCase):
 def test_description_uses_only_own_line_or_adjacent_contact_heading(self):
  d=extract_public_social_contacts(SOURCE,DESCRIPTION)
  self.assertEqual([(x['channel'],x['url'],x['label']) for x in d],[
   ('phone','tel:84957976336','в Москве и Московской области'),
   ('phone','tel:88007003660','в Санкт-Петербурге и Ленинградской области'),
   ('email','mailto:feedback@366.ru','Круглосуточный прием вопросов, претензий, предложений')])
 def test_contact_rows_remove_contact_values_but_preserve_specific_role(self):
  html='''<div role="dialog" aria-label="Контакты"><div role="listitem">Телефон<br><a href="tel:+74957406799">+7 (495) 740-67-99</a></div>
  <div role="listitem"><a href="/id123">Никита Науменко</a><br>Для корпоративных клиентов<br><a href="tel:+79885838874">+7 (988) 583-88-74</a><br><a href="mailto:naumnikita95@gmail.com">naumnikita95@gmail.com</a></div>
  <div role="listitem">По вопросам сотрудничества<br><a href="tel:+79152904455">+7 (915) 290-44-55</a><br><a href="mailto:igor.lobykin@goodkitchen.su">igor.lobykin@goodkitchen.su</a></div></div>'''
  d=extract_public_social_contacts('https://vk.com/good_kitchen_su',html)
  self.assertEqual([x['label'] for x in d if x['channel']=='phone'],['','Никита Науменко · Для корпоративных клиентов','По вопросам сотрудничества'])
  self.assertEqual([x['label'] for x in d if x['channel']=='email'],['Никита Науменко · Для корпоративных клиентов','По вопросам сотрудничества'])
  self.assertEqual(len([x for x in d if x['channel']=='phone']),3)
 def test_plain_phone_without_role_has_empty_label(self):
  d=extract_public_social_contacts(SOURCE,'<div class="group_description">Мы любим свою работу и каждый день стараемся для вас.\n\n+7 (495) 797-63-36</div>')
  self.assertEqual(d[0]['label'],'')
 def test_one_number_many_formats_preserves_roles_without_duplicate_endpoint(self):
  facts=dict(vk=[SOURCE],phones=['+7 (495) 797-63-36'])
  html=DESCRIPTION+'<div class="group_contacts"><div class="group_contact">Телефон: <a href="tel:+74957976336">+7 (495) 797-63-36</a></div></div>'
  enrich_public_social_contacts(facts,lambda _:html,max_urls=1)
  self.assertEqual(facts['phones'],['+7 (495) 797-63-36','88007003660'])
 def test_telegram_description_not_entire_marketing_paragraph(self):
  html='<div class="tgme_page_description">Лучший магазин с большим ассортиментом.\nПо рекламе: @manager_one\nЗаказы: sales@example.org</div>'
  d=extract_public_social_contacts('https://t.me/shopnews',html)
  self.assertEqual([x['label'] for x in d],['По рекламе','Заказы'])

 def test_saved_projection_deduplicates_equivalent_phones_without_rewriting_original(self):
  from tempfile import TemporaryDirectory
  from pathlib import Path
  from copy import deepcopy
  from social_contact_overlay import SocialContactOverlay
  with TemporaryDirectory() as tmp:
   overlay=SocialContactOverlay(Path(tmp)/'overlay.sqlite3')
   overlay.put(SOURCE,dict(phones=['84957976336','74957976336','88007003660']))
   original=dict(vk=[SOURCE],phones=['+7 (495) 797-63-36','74957976336'])
   before=deepcopy(original)
   self.assertEqual(overlay.apply(original)['phones'],['+7 (495) 797-63-36','88007003660'])
   self.assertEqual(original,before)
   original['locked_fields']=['phones']
   self.assertEqual(overlay.apply(original)['phones'],original['phones'])

if __name__=='__main__':unittest.main()
