"""Read-only live UI regression: no searches, exports or history writes."""
import re
from playwright.sync_api import sync_playwright

FORBIDDEN = [
    'Ниши · необязательно',
    'Без ограничения по нише — ищем организации',
    'Совпадений нет. Причины — в консоли.',
    'Нет официального сайта в карточке. Соцсети и мессенджеры не считаются сайтом.',
    'Только опубликованные ссылки и почта. Телефон проверяется отдельно.',
    'Условия отбора · И', 'Контакты · И',
    'Найденные точки без дублей · свежий снимок каждой точки.',
]

def main():
    with sync_playwright() as p:
        browser=p.chromium.launch(channel='chrome',headless=True)
        try:
            page=browser.new_page()
            posts=[]
            def no_writes(route):
                if route.request.method=='GET': route.continue_()
                else:
                    posts.append(route.request.url)
                    route.abort()
            page.route('**/api/**',no_writes)
            page.goto('http://127.0.0.1:8766/',wait_until='networkidle')
            body=page.locator('body').inner_text()
            for text in FORBIDDEN:
                assert text not in body, 'Unwanted text remains: '+text
            page.locator('#view-history').click()
            button=page.locator('#history-select-all')
            assert button.count()==1, 'Missing select-all button'
            n=page.locator('#all-history-rows input[type=checkbox]').count()
            assert n>0, 'Live history must have points for regression'
            origins=page.locator('.history-origin').all_text_contents()
            assert all(re.fullmatch(r'\d{2}\.\d{2},? \d{2}:\d{2}',x) for x in origins), origins[:2]
            button.click()
            assert page.locator('#all-history-rows input:checked').count()==n
            assert button.inner_text()=='Снять выбор'
            page.locator('#all-history-rows input[type=checkbox]').first.uncheck()
            assert page.locator('#all-history-rows input:checked').count()==n-1
            assert button.inner_text()=='Выбрать все'
            button.click()
            assert page.locator('#all-history-rows input:checked').count()==n
            button.click()
            assert page.locator('#all-history-rows input:checked').count()==0
            assert not posts, posts
            print('PASS: removed copy; date-only history; select all/individual deselect/clear; no API writes; points='+str(n))
        finally:
            browser.close()
if __name__=='__main__':main()
