"""Regression: removing the optional serial column must not shift lead fields."""
import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import google_base as g
class OptionalNumberTests(unittest.TestCase):
    def test_without_serial_column_preserves_contacts_and_status(self):
        headers=[h for h in g.HEADERS if h!='№']
        data={'Название':'Тестовая химчистка','Сайт':'https://example.org/','Ссылка ЯК':'https://yandex.ru/maps/org/test/123456789/','Оценка':'3,8','Отзывов':'27','Точек':'2','Номер':'+7 (495) 000-00-00','Почта для сотрудничества':'test@example.org','Адрес':'Москва, Тестовая улица, 1','Статус':'Клиент','Добавлен':'20.10.2026','Примечание':'Тестовая запись','Вердикт':'Тестовый вердикт'}
        payload={'sheets':[{'properties':{'sheetId':0,'title':'Заказчики'},'data':[{'startRow':0,'rowData':[{'values':[{'formattedValue':h} for h in headers]},{'values':[{'formattedValue':data[h]} for h in headers]}]}]}]}
        rows=g.parse_grid(payload)
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['name'],data['Название'])
        self.assertEqual(rows[0]['phones'],[data['Номер']])
        self.assertEqual(rows[0]['emails'],[data['Почта для сотрудничества']])
        self.assertEqual(rows[0]['source_status'],'Клиент')
        self.assertEqual(rows[0]['rating'],3.8)
        self.assertEqual(rows[0]['source_fields']['Вердикт'],'Тестовый вердикт')
if __name__=='__main__':unittest.main()
