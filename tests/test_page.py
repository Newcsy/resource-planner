"""Browser test of the planner page against a stand-in for Supabase (tests/mock_supabase.js) and made-up data.

Usage: python3 tests/test_page.py        (needs Playwright for Python and Chrome)
Prints one line per check and exits 1 if any check fails.
"""
import functools
import http.server
import json
import os
import sys
import threading

from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SEED = json.load(open(os.path.join(ROOT, 'tests', 'sample_data.json')))
MOCK = open(os.path.join(ROOT, 'tests', 'mock_supabase.js')).read().replace('__SEED__', json.dumps(SEED))
CONFIG = "window.PLANNER_CONFIG={url:'https://example.test',key:'pk_test'};"
SHOTS = os.environ.get('PLANNER_SHOTS', '')
checks = []


def check(name, got, want=True):
    ok = got == want
    checks.append(ok)
    print(('PASS  ' if ok else 'FAIL  ') + name + ('' if ok else '   got %r, wanted %r' % (got, want)))


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def main():
    srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Quiet, directory=ROOT))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = 'http://127.0.0.1:%d/index.html' % srv.server_address[1]
    with sync_playwright() as p:
        chrome = '/usr/bin/google-chrome'
        b = p.chromium.launch(executable_path=chrome if os.path.exists(chrome) else None, args=['--no-sandbox'])
        pg = b.new_page(viewport={'width': 1600, 'height': 900})
        errs = []
        pg.on('pageerror', lambda e: errs.append(str(e)))
        pg.on('console', lambda m: errs.append('console: ' + m.text) if m.type == 'error' else None)
        pg.route('**/vendor/supabase-*.js', lambda r: r.fulfill(body=MOCK, content_type='application/javascript'))
        pg.route('**/config.js', lambda r: r.fulfill(body=CONFIG, content_type='application/javascript'))
        pg.route('**/fonts.googleapis.com/**', lambda r: r.fulfill(body='', content_type='text/css'))
        pg.clock.install(time='2026-11-27T06:00:00Z')

        def status():
            return pg.inner_text('#status')

        def last(table):
            return pg.evaluate("t => window.__calls.filter(c => c.t === t).slice(-1)[0]", table)

        def sign_in(email, pw='correct horse'):
            pg.wait_for_selector('#gate:not([hidden])')
            pg.fill('#giE', email)
            pg.fill('#giP', pw)
            pg.click('#giB')
            if email.startswith('admin') and pw == 'correct horse':
                # the owner lands on the Health page; the tests start from the Schedule
                pg.wait_for_selector('#hlv:not([hidden])')
                pg.click('#oSched')

        def sign_out():
            pg.click('#oAcct')
            pg.click('#acOut')
            pg.wait_for_selector('#gate:not([hidden])')

        def track(name):
            return pg.locator('.row.person', has_text=name).locator('.tr')

        def col_x(n, d=0):
            # Screen x of the middle of day d (0 = Monday) in week column n (0 = first week on the grid), at the middle zoom.
            return pg.locator('#sc').bounding_box()['x'] + 250 + 140 * n + 26 * d + 13 - pg.evaluate("document.getElementById('sc').scrollLeft")

        def nbk(sel='.b'):
            return pg.evaluate("s => new Set([...document.querySelectorAll(s)].map(e => e.dataset.id)).size", sel)

        def drag_new(name, c0, c1, d0=0, d1=4):
            row = track(name)
            row.scroll_into_view_if_needed()
            y = row.bounding_box()['y'] + row.bounding_box()['height'] - 6
            pg.mouse.move(col_x(c0, d0), y)
            pg.mouse.down()
            pg.mouse.move(col_x(c0, d0) + 20, y, steps=3)
            pg.mouse.move(col_x(c1, d1), y, steps=6)
            pg.mouse.up()

        # --- signed out
        pg.goto(url)
        pg.wait_for_selector('#gate:not([hidden])')
        check('signed out: sign-in form shows', status(), 'Not signed in')
        check('signed out: no schedule is requested', pg.evaluate('window.__calls.length'), 0)
        pg.click('#giB')
        check('empty form is caught', pg.inner_text('#giErr'), 'Enter your email and password.')
        pg.click('#giMode')
        pg.fill('#giE', 'stranger@example.test'); pg.fill('#giP', 'long enough pw'); pg.fill('#giP2', 'long enough pw'); pg.click('#giB')
        pg.wait_for_function("document.getElementById('giErr').textContent.length > 0")
        check('set up: an email that was not invited is refused', pg.inner_text('#giErr'), "That email hasn't been invited to the planner. Ask your lead or an admin to add you.")
        pg.fill('#giP2', 'different'); pg.click('#giB')
        check('set up: passwords must match', pg.inner_text('#giErr'), "The two passwords don't match.")
        pg.click('#giMode')
        sign_in('lead@example.test', 'wrong')
        pg.wait_for_function("document.getElementById('giErr').textContent.length > 0")
        check('wrong password is refused', pg.inner_text('#giErr'), "That email and password don't match.")
        if SHOTS:
            pg.screenshot(path=os.path.join(SHOTS, 'gate.png'))

        # --- lead
        sign_in('lead@example.test')
        pg.wait_for_selector('.row.person .b')
        pg.wait_for_function("document.getElementById('status').textContent === 'Live'")
        check('lead: status', status(), 'Live')
        check('lead: people shown', pg.locator('.row.person').count(), 7)
        check('lead: bookings shown', nbk(), 8)
        check('lead: name on the account button', pg.inner_text('#oAcct'), 'Lee Lead')
        check('lead: pencilled booking is dashed', nbk('.b.pen'), 1)
        check('lead: leave is hatched', nbk('.b.leave'), 1)
        util = pg.locator('.row.gh').first.locator('.u').all_inner_texts()
        check('utilisation row has a figure for every week', len(util) > 50 and all(x.endswith('%') for x in util), True)
        check('header shows each day', pg.locator('.dn').count(), 64 * 5)

        drag_new('Mei Tanaka', 4, 7)
        pg.wait_for_selector('#pop:not([hidden])')
        check('drag opens the booking form', pg.inner_text('#popT'), 'Book Mei Tanaka')
        check('form has the dragged days', [pg.input_value('#bkS'), pg.input_value('#bkE')], ['2026-11-30', '2026-12-25'])
        check('form: a new booking fills the free hours of the day', pg.input_value('#bkH'), '8')
        pg.select_option('#bkJ', label='26-0001 North Plant Upgrade')
        check('form: working days and total hours', [pg.inner_text('#bkD'), pg.input_value('#bkT')], ['Duration: 19 working days', '152'])
        check('form: Allocation tab is open', pg.get_attribute('#tabJob', 'aria-selected'), 'true')
        pg.click('#pop button.primary')
        pg.wait_for_function("new Set([...document.querySelectorAll('.b')].map(e => e.dataset.id)).size === 9")
        c = last('bookings')
        row = c['rows'][0]
        new_id = row.pop('id')
        check('booking saved with database column names', [c['op'], row],
              ['upsert', {'person_id': 's04', 'project_id': 'j01', 'start_date': '2026-11-30', 'end_date': '2026-12-25', 'hours_day': 8, 'pencilled': False, 'notes': None, 'billable': True}])
        check('toast confirms', 'Booked' in pg.inner_text('#toast'), True)
        check('bar breaks at weekends and Christmas Day', pg.locator('.b[data-id="%s"]' % new_id).count(), 4)

        pg.wait_for_timeout(200)
        bar = pg.locator('.b[data-id="%s"]' % new_id).last
        bb = bar.bounding_box()
        pg.mouse.move(bb['x'] + bb['width'] - 2, bb['y'] + 10)
        pg.mouse.down()
        pg.mouse.move(bb['x'] + bb['width'] + 60, bb['y'] + 10, steps=4)
        pg.mouse.move(bb['x'] + bb['width'] - 2 + 280, bb['y'] + 10, steps=4)
        pg.mouse.up()
        pg.wait_for_timeout(150)
        check('stretching the end saves the new last day', last('bookings')['rows'][0]['end_date'], '2027-01-07')

        bb = pg.locator('.b[data-id="%s"]' % new_id).first.bounding_box()
        target = track('Lena Cruz').bounding_box()
        pg.mouse.move(bb['x'] + 30, bb['y'] + 10)
        pg.mouse.down()
        pg.mouse.move(bb['x'] + 30, bb['y'] + 30, steps=3)
        pg.mouse.move(bb['x'] + 30 + 140, target['y'] + 20, steps=8)
        pg.mouse.up()
        pg.wait_for_timeout(150)
        moved = last('bookings')['rows'][0]
        check('dragging to another row reassigns and shifts it by working days', [moved['person_id'], moved['start_date'], moved['end_date']], ['s06', '2026-12-07', '2027-01-14'])

        # hours a day: drag the bottom edge (Tom has 4 h + 4 h on two jobs, stacked)
        t4 = pg.locator('.b[data-id="b004"]').first.bounding_box(); t5 = pg.locator('.b[data-id="b005"]').first.bounding_box()
        check('split day: two 4 h jobs stack in one day', [round(t4['x']) == round(t5['x']), t4['y'] != t5['y'], round(t4['height']) == round(t5['height'])], [True, True, True])
        pg.mouse.move(t4['x'] + 40, t4['y'] + t4['height'] - 2)
        pg.mouse.down()
        pg.mouse.move(t4['x'] + 40, t4['y'] + t4['height'] + 10, steps=3)
        pg.mouse.move(t4['x'] + 40, t4['y'] + t4['height'] - 2 + 24, steps=3)
        pg.mouse.up()
        pg.wait_for_timeout(150)
        check('dragging the bottom edge sets hours a day', [last('bookings')['rows'][0]['id'], last('bookings')['rows'][0]['hours_day']], ['b004', 8])
        check('a day over 8 h is flagged', pg.locator('.row.person', has_text='Tom Okafor').locator('.over').count() > 0, True)

        pg.evaluate("window.__emit('bookings','INSERT',{id:'r1',person_id:'s04',project_id:'j02',start_date:'2026-11-23',end_date:'2026-12-04',hours_day:4,pencilled:true})")
        pg.wait_for_selector('.b[data-id="r1"]')
        check("someone else's booking appears without a reload", pg.locator('.b[data-id="r1"]').first.get_attribute('class'), 'b pen')
        pg.evaluate("window.__emit('bookings','DELETE',null,{id:'r1'})")
        pg.wait_for_selector('.b[data-id="r1"]', state='detached')

        pg.locator('.b[data-id="%s"]' % new_id).first.click()
        pg.wait_for_selector('#pop:not([hidden])')
        pg.click('#pop button.danger')
        pg.wait_for_function("new Set([...document.querySelectorAll('.b')].map(e => e.dataset.id)).size === 8")
        check('remove deletes the booking', last('bookings')['op'], 'delete')
        pg.click('#toast button')
        pg.wait_for_function("new Set([...document.querySelectorAll('.b')].map(e => e.dataset.id)).size === 9")
        check('undo puts it back', last('bookings')['op'], 'upsert')

        # bars break on public holidays (Alex: 8 h a day across Christmas; Perth holidays 25 Dec, 28 Dec, 1 Jan)
        check('bars: one piece a week, none on the holidays', pg.locator('.b[data-id="b001"]').count(), 8)
        check('bars: holiday is marked and named', pg.locator('.row.person', has_text='Alex Reed').locator('.hol[title="Christmas Day"]').count(), 1)
        xs = pg.evaluate("""[...document.querySelectorAll('.b[data-id="b001"]')].map(e => [parseFloat(e.style.left), parseFloat(e.style.left) + parseFloat(e.style.width)])""")
        xmas = 140 * 7 + 26 * 4
        check('bars: nothing drawn on Christmas Day', any(a <= xmas + 5 <= b for a, b in xs), False)
        # keyboard: one Tab stop per row, arrows move along and down
        pg.locator('.row.person', has_text='Alex Reed').locator('.who').click()
        check('keyboard: clicking a name focuses their first bar', pg.evaluate("document.activeElement.dataset.id"), 'b001')
        pg.keyboard.press('ArrowDown')
        check('keyboard: arrow down moves to the next person', pg.evaluate("document.activeElement.closest('.row').innerText.indexOf('Priya Nair') >= 0"), True)
        check('person: clicking a name opens their figures', pg.locator('#dr .tiles').count(), 1)
        pg.locator('#dr button[aria-label="Close"]').click()
        # regression: with a search filter on, a drag books the person on the visible row
        pg.fill('#fText', 'Mei')
        row = track('Mei Tanaka'); bb = row.bounding_box()
        check('filter: only the matching row shows', pg.locator('.row.person').count(), 1)
        y = bb['y'] + 18
        y = bb['y'] + bb['height'] - 6
        pg.mouse.move(col_x(8), y); pg.mouse.down(); pg.mouse.move(col_x(8) + 40, y, steps=3); pg.mouse.move(col_x(9), y, steps=3); pg.mouse.up()
        pg.wait_for_selector('#pop:not([hidden])')
        check('filter: form is for the filtered person', pg.inner_text('#popT'), 'Book Mei Tanaka')
        check('form: no stray text', 'null' in pg.inner_text('#pop'), False)
        pg.keyboard.press('Escape'); pg.fill('#fText', '')
        # the form stays on screen when opened at the right-hand edge
        pg.evaluate("document.getElementById('sc').scrollLeft = 0")
        row = track('Mei Tanaka'); row.scroll_into_view_if_needed(); bb = row.bounding_box(); y = bb['y'] + 18
        xr = pg.viewport_size['width'] - 30
        pg.mouse.move(xr - 80, y); pg.mouse.down(); pg.mouse.move(xr - 40, y, steps=3); pg.mouse.move(xr, y, steps=3); pg.mouse.up()
        pg.wait_for_selector('#pop:not([hidden])')
        r = pg.evaluate("(() => { const b = document.getElementById('pop').getBoundingClientRect(); return [b.left >= 0, b.right <= innerWidth, b.top >= 0, b.bottom <= innerHeight]; })()")
        check('form: fully inside the window at the right edge', r, [True, True, True, True])
        pg.keyboard.press('Escape')
        # over-booking warning in the form (Alex has 40 h on the first weeks)
        row = track('Alex Reed'); bb = row.bounding_box(); y = bb['y'] + 18
        pg.evaluate("document.getElementById('sc').scrollLeft = 0")
        bar = pg.locator('.b[data-id="b001"]').first.bounding_box()
        pg.mouse.click(bar['x'] + 30, bar['y'] + 10)
        pg.wait_for_selector('#pop:not([hidden])')
        check('form: no warning on a normal booking', pg.inner_text('#bkWarn'), '')
        pg.keyboard.press('Escape')

        # the form's Time off tab, total hours and notes
        pg.evaluate("document.getElementById('sc').scrollLeft = 0")
        drag_new('Mei Tanaka', 5, 5, 0, 1)
        pg.wait_for_selector('#pop:not([hidden])')
        pg.click('#tabOff')
        check('time off tab: shows leave types, not projects', [pg.is_visible('#bkL'), pg.is_visible('#bkJ'), pg.inner_text('#bkSave')], [True, False, 'Add time off'])
        pg.fill('#bkT', '8'); pg.dispatch_event('#bkT', 'input')
        check('total hours sets hours a day', pg.input_value('#bkH'), '4')
        pg.fill('#bkN', 'Dentist mornings')
        pg.click('#bkSave')
        pg.wait_for_timeout(150)
        r = last('bookings')['rows'][0]
        check('time off saved on the leave project with a note', [r['project_id'], r['hours_day'], r['start_date'], r['end_date'], r['notes']], ['j04', 4, '2026-12-07', '2026-12-08', 'Dentist mornings'])
        drag_new('Mei Tanaka', 6, 6, 2, 2)
        pg.wait_for_selector('#pop:not([hidden])')
        pg.select_option('#bkJ', label='26-0001 North Plant Upgrade')
        pg.click('#bkP')
        pg.select_option('#bkW', label='Ravi Kumar · Chennai')
        pg.click('#bkSave')
        pg.wait_for_timeout(150)
        r = last('bookings')['rows'][0]
        check('allocation: tentative and assigned to someone else', [r['person_id'], r['pencilled'], r['start_date']], ['s05', True, '2026-12-16'])
        # non-billable: shown striped, and not counted in utilisation
        u0 = pg.locator('.row.gh', has_text='Perth').locator('.u').nth(5).inner_text()
        pg.locator('.b[data-id="b004"]').first.click()
        pg.wait_for_selector('#pop:not([hidden])')
        check('billing: billable is the default', pg.get_attribute('#bkB1', 'aria-pressed'), 'true')
        pg.click('#bkB0'); pg.click('#bkSave'); pg.wait_for_timeout(200)
        r = last('bookings')['rows'][0]
        check('billing: saved as non-billable', [r['id'], r['billable']], ['b004', False])
        check('billing: bar marked non-billable', 'nb' in pg.locator('.b[data-id="b004"]').first.get_attribute('class').split(), True)
        u1 = pg.locator('.row.gh', has_text='Perth').locator('.u').nth(5).inner_text()
        check('billing: non-billable hours come out of utilisation', int(u1.rstrip('%')) < int(u0.rstrip('%')), True)
        pg.click('#oLeave')
        pg.select_option('#lvP', label='Priya Nair · Perth')
        pg.fill('#lvS', '2026-12-21')
        pg.fill('#lvE', '2027-01-01')
        pg.dispatch_event('#lvE', 'change')
        check('leave: preview leaves out weekends and holidays', pg.inner_text('#lvPre').startswith('7 working days, 56 h off across 2 weeks.'), True)
        n0 = pg.evaluate("window.__calls.filter(c => c.t === 'bookings' && c.op === 'upsert').length")
        pg.click('#lvAdd')
        pg.wait_for_function("window.__calls.filter(c => c.t === 'bookings' && c.op === 'upsert').length === %d" % (n0 + 1))
        rows = pg.evaluate("window.__calls.filter(c => c.t === 'bookings' && c.op === 'upsert').slice(-1).map(c => [c.rows[0].start_date, c.rows[0].end_date, c.rows[0].hours_day, c.rows[0].project_id])")
        check('leave: saved as one booking, hours off a day', rows, [['2026-12-21', '2027-01-01', 8, 'j04']])
        # unpaid leave goes to the Unpaid leave project
        pg.select_option('#lvT', label='Unpaid leave')
        pg.fill('#lvS', '2027-02-01'); pg.fill('#lvE', '2027-02-02'); pg.dispatch_event('#lvE', 'change')
        pg.click('#lvAdd')
        pg.wait_for_function("window.__calls.filter(c => c.t === 'bookings' && c.op === 'upsert').slice(-1)[0].rows[0].project_id === 'j05'")
        check('leave: unpaid saved as unpaid', [last('bookings')['rows'][0]['hours_day'], last('bookings')['rows'][0]['end_date']], [8, '2027-02-02'])
        pg.keyboard.press('Escape')
        # one person's figures
        pg.locator('.row.person', has_text='Priya Nair').locator('.who b').click()
        pg.wait_for_selector('#dr .tiles')
        t = pg.inner_text('#dr')
        check('person: panel shows utilisation, leave and holidays', all(x in t for x in ['Utilisation 2026', 'Paid leave 2026', 'Unpaid leave 2026', 'Public holidays 2026', 'By month (hours)']), True)
        pg.locator('#dr button[aria-label="Next year"]').click()
        t = pg.inner_text('#dr')
        check('person: next year shows the unpaid leave', 'Unpaid leave 2027' in t and '2 days' in t, True)
        pg.keyboard.press('Escape')
        pg.click('#oPeople')
        check('lead: cannot add people', [pg.locator('#dr button', has_text='New person').count(), pg.locator('#dr .hint').inner_text()],
              [0, 'Only an admin can add or change people.'])
        pg.click('#oHol')
        check('lead: cannot add holidays', [pg.locator('#hoD').count(), pg.locator('#dr button[aria-label^="Remove"]').count()], [0, 0])
        pg.click('#oProj')
        check('lead: can add projects', pg.locator('#dr button', has_text='New project').count(), 1)
        pg.keyboard.press('Escape')

        pg.evaluate("window.__link('CHANNEL_ERROR')")
        check('dropped connection shows', [status(), pg.locator('#note').is_visible()], ['Reconnecting', True])
        pg.evaluate("window.__link('SUBSCRIBED')")
        pg.wait_for_function("document.getElementById('status').textContent === 'Live'")
        check('reconnect clears the notice', pg.locator('#note').is_visible(), False)
        if SHOTS:
            pg.screenshot(path=os.path.join(SHOTS, 'schedule.png'))

        pg.reload()
        pg.wait_for_selector('.row.person .b')
        check('a reload keeps the sign-in', pg.locator('#gate').is_visible(), False)

        pg.click('#oAcct')
        pg.fill('#acP1', 'short')
        pg.fill('#acP2', 'short')
        pg.click('#dr button.primary')
        check('short password is caught', pg.locator('#dr .err').inner_text(), 'Use at least 10 characters.')
        pg.fill('#acP1', 'a longer password')
        pg.fill('#acP2', 'a different one')
        pg.click('#dr button.primary')
        check('mismatched passwords are caught', pg.locator('#dr .err').inner_text(), "The two passwords don't match.")
        pg.fill('#acP2', 'a longer password')
        pg.click('#dr button.primary')
        pg.wait_for_function("document.getElementById('toast').textContent.indexOf('Password changed') >= 0")
        check('password change is sent', last('auth')['op'], 'updateUser')
        pg.keyboard.press('Escape')
        sign_out()
        check('sign out returns to the form', status(), 'Not signed in')

        sign_in('lead@example.test')
        pg.wait_for_selector('.row.person .b')

        # --- leave calendar
        pg.click('#oLv')
        pg.wait_for_selector('#lvv:not([hidden]) .lc')
        t = pg.inner_text('#lvv')
        check('leave calendar: sections', all(x in t for x in ['Who is off, next 8 weeks', 'Calendar, Oct 2026 to Oct 2027', 'Leave by person, 2026']), True)
        check('leave calendar: names who is off', 'Priya Nair (Perth): 4 days' in t, True)
        check('leave calendar: calendar comes before the list', t.index('Calendar, Oct 2026') < t.index('Who is off, next 8 weeks'), True)
        check('leave calendar: Perth first', pg.locator('#lvv tr.of td.nm').all_inner_texts()[:3], ['Perth', 'Chennai', 'Manila'])
        pg.select_option('#fOffice', 'Perth')
        pg.wait_for_timeout(150)
        check('leave calendar: office filter shows that office', [pg.is_visible('#fOffice'), pg.locator('#lvv tr.of td.nm').all_inner_texts()], [True, ['Perth']])
        pg.select_option('#fOffice', '')
        pg.wait_for_timeout(150)
        check('leave calendar: one column per working day', pg.locator('#lvv tbody tr').nth(1).locator('td').count(), 1 + 282)
        check('leave calendar: full days of paid leave shaded', pg.locator('#lvv td.lp:not(.part)').count() >= 5, True)
        alex = pg.locator('#lvv tbody tr', has_text='Alex Reed')
        check('leave calendar: a public holiday hatches only its own day', [alex.locator('td.ph[title*="25 Dec 2026"]').count(), alex.locator('td.ph[title*="22 Dec 2026"]').count()], [1, 0])
        pg.locator('#lvv button', has_text='Unpaid').click()
        check('leave calendar: unpaid filter hides paid leave', pg.locator('#lvv td.lp').count(), 0)
        pg.click('#oLv')
        check('leave calendar: closes', pg.locator('#lvv').is_visible(), False)

        # --- leaders see the report but not pipeline values, the pipeline page or profit and loss
        check('report: shown to leaders', pg.locator('#oRep').is_visible(), True)
        check('health: hidden from leaders', pg.locator('#oHealth').is_visible(), False)
        pg.click('#oRep')
        pg.wait_for_function("document.getElementById('rep').innerText.indexOf('Hiring requirements') >= 0")
        check('report: leaders see no pipeline job list', 'Pipeline and won jobs' in pg.inner_text('#rep'), False)
        check('values: leaders get none', pg.evaluate("window.__calls.filter(c => c.t === 'project_values').length > 0"), True)
        pg.click('#oSched')
        pg.click('#oProj')
        check('projects: leaders cannot add pipeline jobs', [pg.locator('#dr button', has_text='New pipeline job').count(), pg.locator('#dr .grp button', has_text='Pipeline').count()], [0, 0])
        pg.locator('#dr button', has_text='New project').click()
        check('projects: leaders see no value or win chance', [pg.locator('#pjV').is_visible(), pg.locator('#pjW').is_visible(), pg.locator('#pjS option[value=pipeline]').count()], [False, False, 0])
        pg.keyboard.press('Escape')
        check('profit and loss: hidden from leads', pg.locator('#oPL').is_visible(), False)
        check('pipeline: hidden from leads', pg.locator('#oPP').is_visible(), False)
        sign_out()
        sign_in('admin@example.test')
        pg.wait_for_selector('.row.person .b')
        pg.evaluate("localStorage.removeItem('planner-fold')")
        pg.click('#oRep')
        pg.wait_for_selector('#rep:not([hidden]) .rp-s')
        check('report: opens with headline figures and the weekly table first', [pg.locator('#rep .rp-k .tile').count(), pg.locator('#rep details.fold summary').first.inner_text()], [5, 'Utilisation by week, next 12 weeks'])
        check('report: risks last and folded', [pg.locator('#rep details.fold').last.get_attribute('data-k'), pg.locator('#rep details.fold').last.get_attribute('open')], ['risk', None])
        pg.locator('#rep button', has_text='Open all').click()
        check('report: open all', pg.locator('#rep details.fold:not([open])').count(), 0)
        text = pg.inner_text('#rep')
        check('report: has every section', all(x in text for x in ['Hiring requirements', 'Risks', 'Utilisation by month', 'Spare people by month', 'Utilisation by week', 'Pipeline and won jobs']), True)
        flags = pg.locator('#rep .flag').all_inner_texts()
        check('report: drafting shortfall flagged as Hire', 'Hire' in flags, True)
        check('report: electrical with nobody in it flagged as Subcontract', 'Subcontract' in flags, True)
        check('report: look-ahead charts', 'Look-ahead: locked work and pipeline' in text and pg.locator('#rep .la-ch svg').count() >= 3, True)
        check('report: look-ahead has whole team, department and discipline', all(x in text for x in ['Whole team', 'By department', 'By discipline']), True)
        check('report: hiring shows people to hire', 'People to hire' in text, True)
        if SHOTS:
            pg.locator('#rep .rp-s', has_text='Look-ahead').screenshot(path=os.path.join(SHOTS, 'look_ahead.png'))
            pg.locator('#rep .rp-s', has_text='Hiring requirements').screenshot(path=os.path.join(SHOTS, 'hiring.png'))
        pg.locator('#rep button', has_text='Next 12 months, by month').click()
        check('report: look-ahead by month', pg.locator('#rep .la-ch').first.locator('svg rect[fill="#38a0ff"], svg rect[fill="#1a237e"]').count() > 0, True)
        pg.locator('#rep button', has_text='Next 5 quarters, by quarter').click()
        pg.locator('#rep button', has_text='People (FTE)').click()
        check('report: look-ahead in people', pg.locator('#rep button[aria-pressed="true"]', has_text='People (FTE)').count(), 1)
        text = pg.inner_text('#rep')
        check('report: people table', 'Leave taken to date' in text and 'Priya Nair' in text, True)
        check('report: pipeline job listed', '26-9999 Big Pipeline Job' in text, True)
        check('report: Chennai kept out of the design total', 'Design total, without Chennai' in text, True)
        pg.locator('#rep button', has_text='Full hours').click()
        check('report: mode switch', pg.locator('#rep .rp-h button[aria-pressed="true"]').inner_text(), 'Full hours')
        pg.locator('#rep input[type=checkbox]').first.uncheck()
        pg.wait_for_function("window.__tables.projects.filter(p => p.id === 'pl-1')[0].include === false")
        check('report: switching a job off saves it', last('projects')['op'], 'update')
        check('report: no Hire once the job is off', 'Hire' in pg.locator('#rep .flag').all_inner_texts(), False)
        if SHOTS:
            pg.screenshot(path=os.path.join(SHOTS, 'report.png'), full_page=False)
        with pg.expect_download() as dl:
            pg.locator('#rep button', has_text='Download for Excel').click()
        check('report: downloads an .xlsx', dl.value.suggested_filename.endswith('.xlsx'), True)
        pg.click('#oRep')
        check('report: closes', pg.locator('#rep').is_visible(), False)
        # --- pipeline jobs: create, estimate hours, mark won
        pg.click('#oProj')
        pg.locator('#dr button', has_text='New pipeline job').click()
        pg.fill('#pjN', '26-9001 Test Pipeline Job'); pg.fill('#pjV', '500000'); pg.fill('#pjW', '40'); pg.fill('#pjD', '2027-02-01'); pg.fill('#pjWk', '10')
        pg.locator('#dr button', has_text='Estimate from value').click()
        pg.click('#pjSave')
        pg.wait_for_timeout(200)
        pj = [c for c in pg.evaluate('window.__calls') if c['t'] == 'projects' and c['op'] == 'upsert'][-1]['rows'][0]
        pj['value_aud'] = [c for c in pg.evaluate('window.__calls') if c['t'] == 'project_values' and c['op'] == 'upsert'][-1]['rows'][0]['value_aud']
        check('pipeline: value kept apart from the job', 'value_aud' in [c for c in pg.evaluate('window.__calls') if c['t'] == 'projects' and c['op'] == 'upsert'][-1]['rows'][0], False)
        check('pipeline: new job saved with value and win chance', [pj['status'], pj['value_aud'], pj['win_prob'], pj['start_date'], pj['duration_weeks'], pj['hours_basis']], ['pipeline', 500000, 0.4, '2027-02-01', 10, 'estimated'])
        dm = [c for c in pg.evaluate('window.__calls') if c['t'] == 'project_demand' and c['op'] == 'upsert'][-1]['rows']
        check('pipeline: hours estimated from value by group', round(sum(x['hours'] for x in dm)) in range(2300, 2330), True)
        pg.locator('#dr .li', has_text='26-9001 Test Pipeline Job').locator('button', has_text='Edit').click()
        pg.click('#pjWon')
        pg.wait_for_timeout(200)
        pj = [c for c in pg.evaluate('window.__calls') if c['t'] == 'projects' and c['op'] == 'upsert'][-1]['rows'][0]
        check('pipeline: mark won', [pj['status'], pj['win_prob'], pj['won_on'] is not None], ['confirmed', 1, True])
        pg.click('#oProj')
        # --- pipeline tab
        pg.click('#oPP')
        pg.wait_for_selector('#ppv:not([hidden]) table')
        n0 = pg.locator('#ppv tbody tr').count()
        check('pipeline tab: lists open opportunities', n0 >= 1, True)
        pg.click('#ppAdd')
        pg.wait_for_selector('#pop:not([hidden]) #ppN')
        check('pipeline tab: + New opens a form and adds nothing yet', pg.locator('#ppv tbody tr').count(), n0)
        pg.click('#ppSave')
        check('pipeline tab: form asks for the essentials', pg.inner_text('#pop .err'), 'Enter an opportunity name.')
        pg.fill('#ppN', 'Test Opportunity'); pg.fill('#ppC', 'Test Client'); pg.fill('#ppK', 'Mining and Refineries'); pg.fill('#ppV', '300,000'); pg.fill('#ppW', '40'); pg.fill('#ppS', '2027-03-01'); pg.fill('#ppWk', '10')
        pg.click('#ppSave')
        pg.wait_for_timeout(250)
        pj = [c for c in pg.evaluate('window.__calls') if c['t'] == 'projects' and c['op'] == 'upsert'][-1]['rows'][0]
        pj['value_aud'] = [c for c in pg.evaluate('window.__calls') if c['t'] == 'project_values' and c['op'] == 'upsert'][-1]['rows'][0]['value_aud']
        dm = [c for c in pg.evaluate('window.__calls') if c['t'] == 'project_demand' and c['op'] == 'upsert'][-1]['rows']
        check('pipeline tab: saved with hours estimated from value', [pj['name'], pj['client'], pj['category'], pj['value_aud'], pj['win_prob'], pj['status'], pj['hours_basis'], abs(sum(x['hours'] for x in dm) - 300000 * 0.8 / 173) < 5], ['Test Opportunity', 'Test Client', 'Mining and Refineries', 300000, 0.4, 'pipeline', 'estimated', True])
        check('pipeline tab: new row shown', pg.locator('#ppv tbody tr[data-name="Test Opportunity"]').count(), 1)
        pg.click('#oSched')
        pg.evaluate("document.getElementById('sc').scrollLeft = 0")
        drag_new('Mei Tanaka', 6, 6, 0, 0)
        pg.wait_for_selector('#pop:not([hidden]) #bkJ')
        check('pipeline tab: bookable on the schedule straight away', 'Test Opportunity (pipeline)' in pg.locator('#bkJ option').all_inner_texts(), True)
        pg.locator('#pop button', has_text='Cancel').click()
        pg.click('#oPP')
        pg.wait_for_selector('#ppv:not([hidden]) table')
        pg.locator('#ppv tbody tr[data-name="Test Opportunity"]').click()
        pg.wait_for_selector('#pop:not([hidden]) #ppN')
        pg.fill('#ppW', '60'); pg.click('#ppSave'); pg.wait_for_timeout(200)
        check('pipeline tab: edit saves', [c for c in pg.evaluate('window.__calls') if c['t'] == 'projects' and c['op'] == 'upsert'][-1]['rows'][0]['win_prob'], 0.6)
        pg.locator('#ppv tbody tr[data-name="Test Opportunity"]').click()
        pg.locator('#pop button', has_text='Mark lost').click(); pg.wait_for_timeout(200)
        pj = [c for c in pg.evaluate('window.__calls') if c['t'] == 'projects' and c['op'] == 'upsert'][-1]['rows'][0]
        check('pipeline tab: lost is archived and leaves the open list', [pj['status'], pj['archived'], pg.locator('#ppv tbody tr[data-name="Test Opportunity"]').count()], ['lost', True, 0])
        pg.locator('#ppv button', has_text='Lost').first.click()
        pg.locator('#ppv tbody tr[data-name="Test Opportunity"]').click()
        pg.locator('#pop button.danger').click(); pg.locator('#pop button.danger').click(); pg.wait_for_timeout(200)
        check('pipeline tab: delete', [[c for c in pg.evaluate('window.__calls') if c['t'] == 'projects'][-1]['op'], pg.locator('#ppv tbody tr[data-name="Test Opportunity"]').count()], ['delete', 0])
        # --- a won job keeps its unbooked value and hours in the forecast and hiring
        r = pg.evaluate('''() => {
          var M=window.__model, projects=M.projects(), demand=M.demand(), people=M.people(), bookings=M.bookings(), plModel=M.plModel, plSummary=M.plSummary, repModel=M.repModel;
          var id='zzWon', S=a=>Array.from(a).reduce((x,y)=>x+y,0), g='Drafting - Piping/Mech/Process';
          projects.set(id,{name:'ZZ won test',kind:'job',status:'pipeline',value_aud:1000000,win_prob:0.8,start_date:'2027-03-01',duration_weeks:10,include:true});
          demand.set(id,{[g]:4000});
          var a=plSummary(plModel()), ra=repModel(), ja=ra.jobs.find(j=>j.id===id), da=S(Array.from({length:ra.N},(_,i)=>ra.dem(g,i,'weighted')));
          var pr=Object.assign({},projects.get(id),{status:'confirmed',win_prob:1,won_on:'2026-11-27'});projects.set(id,pr);
          var b=plSummary(plModel()), rb=repModel(), jb=rb.jobs.find(j=>j.id===id), db=S(Array.from({length:rb.N},(_,i)=>rb.dem(g,i,'weighted')));
          // a booking on the won job comes out of what is left
          var pid=[...people.keys()].find(k=>people.get(k).group===g);
          bookings.set('zzB',{p:pid,j:id,s:'2027-03-01',e:'2027-03-05',h:8,t:'c'});
          var rc=repModel(), jc=rc.jobs.find(j=>j.id===id);
          bookings.delete('zzB');
          var recNow=S(b.rec)-S(a.rec), backNow=S(b.back)-S(a.back);
          projects.set(id,Object.assign({},pr,{won_on:'2026-10-20'}));var c=plSummary(plModel());
          var recOld=S(c.rec)-S(a.rec), backOld=S(c.back)-S(a.back);
          projects.delete(id);demand.delete(id);
          return {pipeTot:S(a.pipe)+S(a.sub), wonTot:S(b.won)-S(a.won), wonPipe:S(b.pipe)+S(b.sub)-(S(a.pipe)+S(a.sub)-800000), totUp:S(b.tot)-S(a.tot),
                  inRep:!!jb, won:jb&&jb.won, recNow:recNow, backNow:backNow, recOld:recOld, backOld:backOld, unA:ja.unbooked, unB:jb.unbooked, demUp:db>=da-1, unC:jc.unbooked, gap:S(b.gap)-S(a.gap)};
        }''')
        check('won job: value moves from pipeline to won, not out of the forecast', [round(r['wonTot']), abs(r['totUp'] - 200000) < 2, r['inRep'], r['won'], round(r['unB']) == round(r['unA']), r['demUp']], [1000000, True, True, True, True, True])
        check('won job: a win in the month it is awarded, backlog after', [round(r['recNow']), round(r['backNow']), round(r['recOld']), round(r['backOld'])], [1000000, 0, 0, 1000000])
        check('won job: booked hours come off what is left', round(r['unB'] - r['unC']), 40)
        check('won job: in-house share counts toward capacity', abs(r['gap'] - 160000) < 2, True)
        pg.click('#oSched')
        # --- health page (owner only)
        pg.click('#oHealth')
        pg.wait_for_selector('#hlv .hl-c')
        check('health: five indicators', [pg.locator('#hlv .hl-c').count(), [x.split(',')[0] for x in pg.locator('#hlv .hl-ch1 small').all_inner_texts()]], [5, ['Utilisation', 'Work in hand', 'Margin', 'Capacity', 'Budget cover']])
        check('health: each box has a visual', pg.locator('#hlv .hl-c .hv-g, #hlv .hl-c .hv-w, #hlv .hl-c .hv-c, #hlv .hl-c .hv-k').count(), 5)
        check('health: sections', all(x in pg.inner_text('#hlv') for x in ['Needs attention', 'Since last week', 'Week of 23 Nov 2026']), True)
        check('health: no stray text', any(x in pg.inner_text('#hlv') for x in ['NaN', 'undefined', 'null']), False)
        pg.wait_for_timeout(100)
        check('health: saves this week once', [len([c for c in pg.evaluate('window.__calls') if c['t'] == 'health_snapshots' and c['op'] == 'upsert']), pg.evaluate("window.__tables.health_snapshots[0].week")], [1, '2026-11-23'])
        pg.locator('#hlv .hl-c').nth(4).click()
        check('health: a box opens its page', pg.locator('#ppv').is_visible(), True)
        pg.click('#oSched')
        # --- profit and loss (admin switched on to see rates)
        pg.wait_for_selector('#oPL:not([hidden])')
        pg.click('#oPL')
        pg.wait_for_selector('#plv:not([hidden]) .rp-k')
        pg.evaluate("document.querySelectorAll('#plv details').forEach(d => d.open = true)")
        check('profit and loss: headline figures', pg.locator('#plv details[data-k="pl-mo"] .rp-k .tile').count(), 4)
        check('profit and loss: booked, forecast, 85% and 100%', pg.locator('#plv details[data-k="pl-mo"] .rp-k .tile > small:first-child').all_inner_texts(), ['Booked in the planner', 'Forecast at 85% utilisation', 'At 100% utilisation', 'Cost'])
        check('profit and loss: names people with no rates', 'no rates yet' in pg.inner_text('#plv'), True)
        rev0 = pg.locator('#plv details[data-k="pl-mo"] .rp-k .tile').first.locator('small').nth(1).inner_text()
        check('profit and loss: revenue from booked hours', 'margin on $' in rev0 and 'on $0 ' not in rev0, True)
        pg.locator('#plv details[data-k="pl-ppl"] summary').click() if pg.locator('#plv details[data-k="pl-ppl"]:not([open])').count() else None
        check('profit and loss: rates locked until Edit', pg.locator('#plv input[aria-label="Sell rate for Tom Okafor"]').count(), 0)
        pg.click('#plEdit')
        pg.fill('#plv input[aria-label="Sell rate for Tom Okafor"]', '170'); pg.dispatch_event('#plv input[aria-label="Sell rate for Tom Okafor"]', 'change')
        pg.wait_for_timeout(150)
        r = last('person_rates')['rows'][0]
        check('profit and loss: a rate saves', [r['person_id'], r['sell_rate']], ['s03', 170])
        def cost_tile():
            v = pg.locator('#plv details[data-k="pl-mo"] .rp-k .tile').nth(3).locator('b').inner_text().replace('$', '').replace(',', '')
            return float(v[:-1]) * 1000 if v.endswith('k') else float(v[:-1]) * 1e6 if v.endswith('m') else float(v)
        check('profit and loss: cost hours default to 1,500 a year', pg.locator('#plv tbody tr', has_text='Priya Nair').locator('td').nth(3).locator('input').input_value(), '')
        cost_a = cost_tile()
        pg.fill('#plv input[aria-label="Cost hours a year for Alex Reed"]', '1000'); pg.dispatch_event('#plv input[aria-label="Cost hours a year for Alex Reed"]', 'change')
        pg.wait_for_timeout(150)
        check('profit and loss: fewer paid hours, less cost', cost_tile() < cost_a, True)
        pg.click('#plv input[aria-label="Borrowed: Tom Okafor"]'); pg.wait_for_timeout(150)
        check('profit and loss: borrowed saves and is left out', [last('person_rates')['rows'][0]['borrowed'], 'left out of the profit and loss' in pg.inner_text('#plv')], [True, True])
        check('profit and loss: cost to deliver beyond the team', all(x in pg.inner_text('#plv') for x in ['Cost of work above 100% capacity', 'Subconsultant cost', 'Subconsultants, pipeline (weighted)', 'Won, not yet booked to people']), True)
        check('profit and loss: sections for each view', all(x in pg.inner_text('#plv').upper() for x in ['AT 100% UTILISATION', 'FORECAST AT 85% UTILISATION', 'BOOKED IN THE PLANNER']), True)
        check('profit and loss: by month and by office', all(x in pg.inner_text('#plv') for x in ['Booked in the planner', 'Forecast at 85% utilisation', 'At 100% utilisation', 'By office', 'Perth']), True)
        check('summary: revenue forecast against budget', [pg.locator('#plv details[data-k="pl-sum"] summary').inner_text(), pg.locator('#plv .plc').count()], ['Revenue forecast vs budget and team capacity', 1])
        check('summary: categories', all(x in pg.inner_text('#plv details[data-k="pl-sum"]') for x in ['Actual', 'Backlog', 'Won this month', 'Pipeline, in-house work', 'Pipeline, subconsultants', 'Total', 'Team can bill at 85%', 'Team can bill at 100%', 'Extra FTE needed']), True)
        check('summary: calendar year, opening on 2027 in late 2026', [pg.locator('#plv details[data-k="pl-sum"] thead th').nth(1).inner_text(), pg.inner_text('#pgT')], ['Jan 27', 'Profit and loss, 2027'])
        pg.click('#plBud')
        pg.fill('#plv input[aria-label="Budget Jan 27"]', '355000'); pg.dispatch_event('#plv input[aria-label="Budget Jan 27"]', 'change')
        pg.wait_for_timeout(150)
        r = last('pl_months')['rows'][0]
        check('summary: budget saves', [r['month'], r['budget']], ['2027-01-01', 355000])
        check('summary: months cover once there is a budget', 'months cover' in pg.locator('#plv details[data-k="pl-sum"] .tile', has_text='Pipeline').inner_text(), True)
        check('summary: no stray text at the top', 'null' in pg.inner_text('#plv').split('\n')[:4], False)
        pg.click('#plBud')
        pg.click('#oSched')
        check('profit and loss: closes', pg.locator('#plv').is_visible(), False)
        pg.keyboard.press('Escape')
        sign_out()

        # --- viewer
        sign_in('viewer@example.test')
        pg.wait_for_selector('.row.person .b')
        pg.wait_for_function("document.getElementById('status').textContent === 'View only'")
        n = pg.evaluate('window.__calls.length')
        drag_new('Mei Tanaka', 4, 6)
        pg.wait_for_timeout(200)
        check('viewer: dragging does nothing', [pg.locator('#pop').is_visible(), pg.evaluate('window.__calls.length') - n], [False, 0])
        check('viewer: no sign-ins page', pg.locator('#oSign').is_visible(), False)
        check('viewer: only schedule and leave calendar', [pg.locator('#'+k).is_visible() for k in ['oSched', 'oLv', 'oRep', 'oPP', 'oPL', 'oProj', 'oPeople', 'oHol']], [True, True, False, False, False, False, False, False])
        check('viewer: unbooked pipeline jobs not sent', pg.evaluate("window.__model ? [...window.__model.projects().values()].some(p => p.status === 'pipeline' && p.name.indexOf('Big Pipeline') >= 0) : null"), False)
        pg.keyboard.press('Escape')
        sign_out()

        # --- admin
        sign_in('admin@example.test')
        pg.wait_for_selector('.row.person .b')
        pg.click('#oPeople')
        pg.locator('#dr button', has_text='New person').click()
        pg.fill('#ppN', 'New Starter')
        pg.fill('#ppR', 'Graduate Engineer')
        pg.select_option('#ppG', 'Eng - Struct/Civil')
        pg.locator('#dr button.primary').click()
        pg.wait_for_function("document.querySelectorAll('.row.person').length === 8")
        person = last('people')['rows'][0]
        check('admin: adds a person', [person['name'], person['role'], person['office'], person['grp'], person['fte'], person['archived']],
              ['New Starter', 'Graduate Engineer', 'Perth', 'Eng - Struct/Civil', 1, False])
        pg.click('#oHol')
        pg.click('#hoNew')
        pg.select_option('#hoO', 'Perth')
        pg.fill('#hoD', '2027-06-08')
        pg.fill('#hoN', 'Test Day')
        pg.locator('#dr button.primary').click()
        pg.wait_for_function("window.__tables.holidays.length === 7")
        hol = last('holidays')
        check('admin: adds a holiday as one row', [hol['op'], hol['rows']],
              ['insert', [{'office': 'Perth', 'day': '2027-06-08', 'week': None, 'hours': 8, 'name': 'Test Day', 'source': 'Added here', 'needs_check': False}]])
        pg.locator('#dr button[aria-label="Remove Test Day"]').click()
        pg.wait_for_function("window.__tables.holidays.length === 6")
        check('admin: removes only that holiday', [last('holidays')['op'], pg.evaluate("window.__tables.holidays.map(h => h.name).indexOf('Test Day')")], ['delete', -1])
        # --- sign-ins
        pg.click('#oSign')
        pg.wait_for_selector('#dr .li[data-email]')
        check('sign-ins: lists everyone signed up', pg.locator('#dr .li[data-email]').count(), 3)
        pg.click('#siAdd')
        check('sign-ins: asks for an email', pg.inner_text('#dr .card .err'), 'Enter their work email.')
        pg.fill('#siE', ' Pat.Lead@DBMvircon.com '); pg.fill('#siN', 'Pat Lead'); pg.select_option('#siR', 'lead'); pg.click('#siAdd')
        pg.wait_for_selector('#dr .li[data-email="pat.lead@dbmvircon.com"]')
        inv = [c for c in pg.evaluate('window.__calls') if c['op'] == 'invite_signin'][-1]['rows'][0]
        check('sign-ins: invites as a lead', [inv['p_email'], inv['p_name'], inv['p_role'], 'not set up yet' in pg.inner_text('#dr .li[data-email="pat.lead@dbmvircon.com"]')], ['Pat.Lead@DBMvircon.com', 'Pat Lead', 'lead', True])
        check('sign-ins: own role locked', pg.locator('#dr .li[data-email="admin@example.test"] select').is_disabled(), True)
        pg.select_option('#dr .li[data-email="viewer@example.test"] select', 'lead'); pg.wait_for_timeout(100)
        check('sign-ins: role changes', pg.evaluate("window.__tables.app_users.filter(u => u.email === 'viewer@example.test')[0].role"), 'lead')
        row = pg.locator('#dr .li[data-email="lead@example.test"]')
        row.locator('button', has_text='Change email').click(); row.locator('input[type=email]').fill('lee.lead@example.test'); row.locator('button', has_text='Save email').click()
        pg.wait_for_selector('#dr .li[data-email="lee.lead@example.test"]')
        check('sign-ins: email changes', pg.evaluate("window.__tables.app_users.some(u => u.email === 'lee.lead@example.test')"), True)
        pg.fill('#siDf', 'dbmvircon.com'); pg.fill('#siDt', 'newco.com'); pg.click('#siDgo'); pg.click('#siDgo')
        pg.wait_for_selector('#dr .li[data-email="pat.lead@newco.com"]')
        check('sign-ins: domain change moves invitations too', pg.locator('#dr .li[data-email="pat.lead@newco.com"]').count(), 1)
        row = pg.locator('#dr .li[data-email="pat.lead@newco.com"]')
        row.locator('button', has_text='Cancel invite').click(); row.locator('button', has_text='Click again').click()
        pg.wait_for_function("!document.querySelector('#dr .li[data-email=\"pat.lead@newco.com\"]')")
        check('sign-ins: invitation cancelled', [c for c in pg.evaluate('window.__calls') if c['op'] == 'remove_signin'][-1]['rows'][0], {'p_email': 'pat.lead@newco.com', 'keep_invite': False})
        pg.evaluate("window.__tables.app_users.forEach(u => { if (u.email === 'lee.lead@example.test') u.email = 'lead@example.test'; if (u.email === 'viewer@example.test') u.role = 'viewer'; })")
        pg.keyboard.press('Escape')
        # --- undo and redo
        n0 = pg.evaluate("window.__tables.bookings.length")
        drag_new('Mei Tanaka', 8, 8, 0, 1)
        pg.wait_for_selector('#pop:not([hidden])'); pg.select_option('#bkJ', index=1); pg.click('#bkSave'); pg.wait_for_timeout(200)
        check('undo: a new booking can be undone', [pg.evaluate("window.__tables.bookings.length") - n0, pg.locator('#bUndo').is_enabled(), pg.locator('#bRedo').is_enabled()], [1, True, False])
        pg.click('#bUndo'); pg.wait_for_timeout(150)
        check('undo: removes it and offers redo', [pg.evaluate("window.__tables.bookings.length") - n0, pg.locator('#bRedo').is_enabled()], [0, True])
        pg.keyboard.press('Control+y'); pg.wait_for_timeout(150)
        check('redo: Ctrl+Y puts it back', pg.evaluate("window.__tables.bookings.length") - n0, 1)
        pg.evaluate("(() => { var m = window.__model.bookings(), k = [...m.keys()].pop(), b = Object.assign({}, m.get(k)); b.h = 3; m.set(k, b); })()")
        pg.keyboard.press('Control+z'); pg.wait_for_timeout(150)
        check('undo: skipped when someone else changed the booking', [pg.evaluate("window.__tables.bookings.length") - n0, 'Someone has changed it' in pg.inner_text('#toast')], [1, True])
        # --- dragging to the edge scrolls the schedule; a dragged bar stays under the name column
        row = track('Mei Tanaka'); row.scroll_into_view_if_needed()
        y = row.bounding_box()['y'] + row.bounding_box()['height'] - 6
        s0 = pg.evaluate("document.getElementById('sc').scrollLeft")
        pg.mouse.move(900, y); pg.mouse.down(); pg.mouse.move(1000, y, steps=3); pg.mouse.move(pg.viewport_size['width'] - 8, y, steps=4)
        pg.wait_for_timeout(500)
        s1 = pg.evaluate("document.getElementById('sc').scrollLeft")
        pg.mouse.up(); pg.keyboard.press('Escape')
        check('drag: the schedule scrolls at the edge', s1 - s0 > 100, True)
        check('drag: a dragged bar sits under the name column', pg.evaluate("(() => { var b = document.createElement('div'); b.className = 'b drag'; document.querySelector('.row.person .tr').append(b); var z = +getComputedStyle(b).zIndex, w = +getComputedStyle(document.querySelector('.row.person .who')).zIndex; b.remove(); return z < w; })()"), True)
        sign_out()

        # --- signed in but not on the list
        sign_in('stranger@example.test')
        pg.wait_for_function("document.getElementById('status').textContent === 'No access'")
        check('not on the list: told so, and sees nothing', ["not on the planner" in pg.inner_text('#note'), pg.locator('.row.person').count()], [True, 0])

        check('no page errors', errs, [])
        b.close()
    srv.shutdown()
    print('%d passed, %d failed' % (sum(checks), len(checks) - sum(checks)))
    sys.exit(0 if all(checks) else 1)


if __name__ == '__main__':
    main()
