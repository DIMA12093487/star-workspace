"""TESTONLY screenshot regressions: unbroken counts, inline date labels."""
from test_history_workspace_browser import HistoryWorkspace
class HistoryCountDates(HistoryWorkspace):
 def test_niche_counts_do_not_wrap_and_date_labels_are_inline(self):
  p=self.page;p.goto('http://testonly.invalid/');p.locator('#view-history').click()
  p.evaluate('''()=>{const root=document.querySelector('#history-frequent-niches');root.innerHTML='';const b=document.createElement('button');b.className='history-niche';b.innerHTML='Компьютерный ремонт и услуги <span class="niche-point-count">111</span>';root.append(b);}''')
  for width in (320,390,768,1440):
   p.set_viewport_size({'width':width,'height':1000})
   m=p.locator('#history-frequent-niches .niche-point-count').evaluate('''n=>{const s=getComputedStyle(n),r=n.getBoundingClientRect();return {height:r.height,font:parseFloat(s.fontSize),nowrap:s.whiteSpace,shrink:s.flexShrink}}''')
   self.assertEqual(m['nowrap'],'nowrap');self.assertEqual(m['shrink'],'0');self.assertLess(m['height'],m['font']*2.5)
   for ident in ['history-date-from','history-date-to']:
    result=p.locator('#'+ident).evaluate('''n=>{const label=n.parentElement,range=document.createRange();range.selectNodeContents(label.firstChild);const t=range.getBoundingClientRect(),r=n.getBoundingClientRect();return {inline:t.right<=r.left+1,aligned:Math.abs((t.top+t.bottom-r.top-r.bottom)/2)<=4}}''')
    self.assertTrue(result['inline']);self.assertTrue(result['aligned'])
  self.assertEqual(self.errors,[]);self.assertEqual(self.writes,[])
