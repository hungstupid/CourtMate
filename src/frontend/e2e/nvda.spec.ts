import {test} from '@playwright/test'
import {nvda} from '@guidepup/guidepup'
import {actor, court, slot} from './review-fixtures'
test('NVDA speech',async({browser})=>{
 const o=await actor(browser,'owner',true)
 const v=await court(o.page,'Tennis')
 await slot(o.page,v.id,10)
 const {page}=await actor(browser,'player')
 await page.goto('/?q=Tennis')
 await nvda.start()
 try{
 await page.bringToFront()
 for(let i=0;i<6;i++){await page.keyboard.press('Tab');await page.waitForTimeout(600)}
 console.log(await nvda.spokenPhraseLog())
 }finally{await nvda.stop()}
})
