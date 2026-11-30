import asyncio
import unittest
from unittest.mock import AsyncMock
import public_social_fetch as m

class RenderSettleTests(unittest.TestCase):
    def test_waits_for_public_content_not_just_more_button(self):
        page=type('Page',(),{'wait_for_function':AsyncMock()})()
        asyncio.run(m.wait_vk_public_content(page))
        args=page.wait_for_function.call_args
        self.assertEqual(args.kwargs['arg'],m.VK_PUBLIC)
        self.assertNotIn('group-info-more-info',args.kwargs['arg'])
        self.assertEqual(args.kwargs['timeout'],12000)
        self.assertIn('textContent',args.args[0])

if __name__=='__main__': unittest.main()
