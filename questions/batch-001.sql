-- Batch 001: 30 strategist questions, one per quote id.
-- Apply after migrations/0001_add_question.sql:
--   wrangler d1 execute stoic-quotes --remote --file ../questions/batch-001.sql
-- (from worker/). UPDATEs are idempotent; safe to re-run.
-- Each question is written from the strategist angle: it reframes the quote as a
-- decision, a position, or a move the reader has to make, and invites a reply.

UPDATE quotes SET question = 'A strategist cuts wants before chasing wealth. Which want could you delete this month and feel richer immediately?' WHERE id = 2;
UPDATE quotes SET question = 'What is on your worry list that was never yours to control in the first place?' WHERE id = 3;
UPDATE quotes SET question = 'Which problem are you fighting twice: once in your head, and once if it ever happens?' WHERE id = 4;
UPDATE quotes SET question = 'Identity first, tactics second. Finish the sentence: I am the kind of person who...' WHERE id = 5;
UPDATE quotes SET question = 'Your circle is a strategy, not an accident. Who in yours calls forth your best, and who drains it?' WHERE id = 8;
UPDATE quotes SET question = 'Whoever can anger you controls your next move. Who is holding that lever over you right now?' WHERE id = 9;
UPDATE quotes SET question = 'What are you still trying to control that a strategist would have abandoned long ago?' WHERE id = 11;
UPDATE quotes SET question = 'Same event, two interpretations, two different days. Which view are you choosing today?' WHERE id = 14;
UPDATE quotes SET question = 'Storms reveal skill. What difficulty in your life is secretly building your reputation?' WHERE id = 24;
UPDATE quotes SET question = 'A strategist inventories assets before complaining about gaps. What do you already have that you keep overlooking?' WHERE id = 26;

UPDATE quotes SET question = 'If life is a tale, what makes a chapter good: length, intensity, or meaning?' WHERE id = 316;
UPDATE quotes SET question = 'Where do you plan like you will live forever, but fear like you could die tomorrow?' WHERE id = 319;
UPDATE quotes SET question = 'No port, no favorable wind. What is your port for the next 12 months, in one sentence?' WHERE id = 321;
UPDATE quotes SET question = 'Time is the one budget you cannot refill. Where did yours leak this week?' WHERE id = 322;
UPDATE quotes SET question = 'If today were a separate life, how would you spend the next hour?' WHERE id = 323;
UPDATE quotes SET question = 'Poverty by craving or wealth by enough: which game are you actually playing?' WHERE id = 324;
UPDATE quotes SET question = 'How much of your suffering this week was scheduled before anything actually happened?' WHERE id = 332;
UPDATE quotes SET question = 'Whose scoreboard are you playing on: nature''s, or other people''s opinions?' WHERE id = 344;
UPDATE quotes SET question = 'Anger is a move that usually costs more than the injury. When did it last cost you?' WHERE id = 352;
UPDATE quotes SET question = 'What are you imagining right now that probably will not happen?' WHERE id = 356;
UPDATE quotes SET question = 'What looks difficult mainly because you have not dared to start it?' WHERE id = 367;
UPDATE quotes SET question = 'Destiny guides the willing and drags the unwilling. Which one are you being this week?' WHERE id = 395;

UPDATE quotes SET question = 'You cannot control the board, only your move. What is your move today?' WHERE id = 1079;
UPDATE quotes SET question = 'If happiness is thought quality, what input are you feeding your mind daily?' WHERE id = 1081;
UPDATE quotes SET question = 'Which fact in your life might actually be just a perspective you inherited?' WHERE id = 1082;
UPDATE quotes SET question = 'Less arguing about the good life, more reps. What is one rep you can do today in 10 minutes?' WHERE id = 1083;
UPDATE quotes SET question = 'Which distress could you revoke today simply by changing your estimate of it?' WHERE id = 1084;
UPDATE quotes SET question = 'The best revenge is a better position. How do you become unlike the person who hurt you?' WHERE id = 1087;
UPDATE quotes SET question = 'You will meet the future with today''s weapons. Which weapon are you sharpening now?' WHERE id = 1092;
UPDATE quotes SET question = 'What injury would disappear if you stopped rehearsing it?' WHERE id = 1097;
