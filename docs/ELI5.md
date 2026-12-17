# Table27, explained like you're five

Imagine a very popular restaurant on the biggest party night of the year. Everyone wants
the table by the window, and they all phone at the same second.

**The notebook (Postgres).** The restaurant has one notebook where tables are written
down. Only one person can hold the pen for a given table at a time (a *row lock*), and the
notebook's pages simply won't accept a second name on a table that's taken (a *unique
constraint*). So even if 500 people call at once, exactly one gets the table.

**The line outside (the virtual queue, in Redis).** If everyone rushed in at once, the
staff would be overwhelmed. So people wait in a fair line and are let in a few hundred
at a time.

**"Hold it for me for 5 minutes."** When you pick a table, your name goes in pencil with
a timer. If you don't pay in 5 minutes, the pencil fades by itself. Nobody has to come
and erase it: anyone looking at the notebook just ignores faded pencil. (A helper, the
*worker*, tidies up faded names now and then, but things still work if the helper is
off sick.)

**Paying (Stripe, or a pretend cashier).** The bank calls back to say "they paid". It
sometimes calls twice, so we write down each call's reference number and ignore repeats.
If the money arrives after your pencil faded and someone else took the table, we give
your money back automatically.

**The ticket (a signed QR code).** Your ticket has a secret stamp only the restaurant can
make (an *HMAC signature*), so fake tickets are spotted instantly. At the door, the first
scan crosses it off; a second scan of the same ticket (say, a screenshot sent to a friend)
says "already used".

**The bouncers (security).** Passwords are scrambled so even we can't read them
(*Argon2*). Your "I'm logged in" wristband expires after 10 minutes and is swapped
quietly for a new one. You can only see your own bookings. People who try to guess
passwords quickly get told to slow down (*rate limiting*), and robots get a puzzle
(*Turnstile*).

**Checking it really works.** We pretended to be 500 people grabbing one table at once
(exactly one won), and we ran a crowd simulator (*k6*) to see how much traffic one laptop
can take. That test found that checking passwords was so slow it made everything else
wait. We made password checking cheaper (but still safe, per OWASP) and moved it out of
the way. Before, 1 in 20 page loads took more than 9 seconds; after, 19 in 20 took under
0.04 seconds.
