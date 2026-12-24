import type { Source } from "./preview";

export const fixtures: Record<Source, string> = {
  "Judge.me": `review_id,product_id,variant_id,review_date,rating,body,language,source,hidden
1,A,AS,2026-04-04,4,"Beautiful fabric, but runs small",en,web,false
2,B,BM,2026-04-05,2,The seams are uneven and the fabric is rough,en,email,false
3,A,AL,2026-04-06,4,True to size and very comfortable,en,web,false
4,A,AL,2026-04-07,2,Too long,en,web,true`,
  Yotpo: `Review ID,Product ID,Review Date,Review Score,Review Content,Review Type,Published
1,A,2026-03-06,3,Good quality but poor value,Product Review,Yes
2,B,2026-03-07,4,Soft material but itchy,Product Review,Yes
3,B,2026-03-08,2,Runs large. Returned it.,Product Review,Yes
4,,2026-03-09,5,Easy exchange,Site Review,Yes`,
  "Generic CSV": `review_id,product_id,date,rating,text,language,source
1,A,2026-05-01,4,Beautiful fabric but runs small,en,web
2,A,2026-05-02,3,True to size but too long,en,web
3,B,2026-05-03,2,Runs small. Returned it. Poor stitching.,en,email
4,B,2026-05-04,4,Comfortable and great value,en,web
5,B,2026-05-05,3,Soft material but it pilled,en,email
6,A,2026-05-06,4,Fit is fine. Good quality.,en,web
7,A,2026-05-07,2,Too big. Easy exchange.,en,web
8,B,2026-05-08,3,Soft but scratchy,en,email
9,B,2026-05-01,4,Beautiful fabric but runs small,en,syndicated
10,,2026-05-09,5,Great shop,en,web`,
};
