"""What lumen-notes's window tells: a big file on its way, one of many tables, a pressed button. On Xvfb, with
the program as it is installed: window_test.py PREFIX/bin/lumen-notes."""
import importlib.machinery, importlib.util, os, sys, tempfile, time, unittest

loader = importlib.machinery.SourceFileLoader("lumen_notes", sys.argv.pop(1))
notes = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
sys.dont_write_bytecode = True
loader.exec_module(notes)
from gi.repository import GLib, Gtk

app = notes.Notes()
app.register(None)
_ = notes._


def until(true, ms=8000):
    end = time.monotonic() + ms / 1000
    while not true() and time.monotonic() < end:
        if not GLib.MainContext.default().iteration(False):
            time.sleep(.002)
    return true()


def walk(w):
    yield w
    if isinstance(w, Gtk.Container):
        for c in w.get_children():
            yield from walk(c)


def look(button, state):
    """The bytes of a button drawn in a state."""
    import cairo
    button.set_state_flags(state, False)
    until(lambda: False, 400)       # the theme's transitions
    size = button.get_allocation()
    s = cairo.ImageSurface(cairo.FORMAT_ARGB32, size.width, size.height)
    button.draw(cairo.Context(s))
    s.flush()
    button.unset_state_flags(state)
    return bytes(s.get_data())


class WindowTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.errors = []
        self.old, notes.Window._error = notes.Window._error, lambda w, text: self.errors.append(text)

    def tearDown(self):
        for w in app.get_windows():
            w.destroy()
        notes.Window._error = self.old
        self.dir.cleanup()

    def file(self, name, text):
        path = os.path.join(self.dir.name, name)
        with open(path, "w") as f:
            f.write(text)
        return path

    def page(self, w):
        return w.page.get_text(*w.page.get_bounds(), True)

    def test_analysed_once(self):
        analyze, times = notes.md.analyze, []
        notes.md.analyze = lambda text: times.append(1) or analyze(text)
        try:
            w = app.window(self.file("a.md", "# Title\n\nSome **words**\n"))
            until(lambda: False, 200)
            self.assertEqual((len(times), w.reading, self.page(w)), (1, True, "Title\n\nSome words\n"))
        finally:
            notes.md.analyze = analyze

    def test_big_file(self):
        path = self.file("big.md", "Some **bold** words\n\n" * 20_000)
        w = app.window(path)
        self.assertEqual((w.path, w.header.get_subtitle(), w.view.get_editable()), (None, _("Opening…"), False))
        self.assertEqual(w.get_title(), "big.md")
        self.assertTrue(w.spinner.get_visible())
        self.assertFalse(w.lookup_action("save").get_enabled() or w.lookup_action("mode").get_enabled())
        self.assertIs(app.show_file(path), w)
        self.assertTrue(until(lambda: w.path == path))
        self.assertTrue(self.page(w).startswith("Some bold words\n"))
        self.assertTrue(w.reading and w.lookup_action("save").get_enabled() and w.pencil.get_sensitive())
        self.assertFalse(w.spinner.get_visible() or w.source.get_modified())
        self.assertEqual(w.header.get_subtitle(), self.dir.name)
        w.lookup_action("mode").activate(None)
        self.assertFalse(w.reading)
        w.source.insert(w.source.get_start_iter(), "New ")
        w.lookup_action("mode").activate(None)          # back to reading is said first
        self.assertTrue(w.spinner.get_visible())
        self.assertTrue(until(lambda: w.reading and not w.spinner.get_visible()))
        self.assertTrue(self.page(w).startswith("New Some bold"))
        w.pencil.set_active(True)
        w.pencil.set_active(False)
        w.pencil.set_active(True)                       # pressed again before it was done
        self.assertTrue(until(lambda: not w.spinner.get_visible()))
        self.assertEqual((w.reading, w.view.get_editable(), w.view.get_buffer()), (False, True, w.source))

    def test_a_text_being_measured_does_not_hold_the_rest(self):
        measuring = GLib.idle_add(lambda: True, priority=125)      # as GTK does, for seconds, with a big text
        try:
            path = self.file("big.md", "word\n" * 50_000)
            w = app.window(path)
            self.assertTrue(until(lambda: w.path == path))
            w.pencil.set_active(True)
            w.pencil.set_active(False)
            self.assertTrue(until(lambda: w.reading and not w.spinner.get_visible()))
        finally:
            GLib.source_remove(measuring)

    def test_big_file_refused_or_closed(self):
        w = app.window(self.file("nul.md", "x" * 200_000 + "\0"))
        self.assertTrue(until(lambda: self.errors))
        self.assertIn(_("It is not a text file."), self.errors[0])
        self.assertEqual((w.path, w.loading, w.reading, w.view.get_editable()), (None, None, False, True))
        w = app.window(self.file("big.md", "word\n" * 50_000))
        w.destroy()
        until(lambda: False, 500)
        self.assertEqual(len(self.errors), 1)

    def test_many_tables(self):
        one = "| a | long |\n|---|---|\n| three | 2 |\n\n[link%d](http://x/%d)\n\n---\n\n- [ ] task\n\n"
        few = app.window(self.file("few.md", "".join(one % (n, n) for n in range(3))))
        self.assertEqual(len(few.view.get_children()), 6)
        w = app.window(self.file("many.md", "".join(one % (n, n) for n in range(120))))
        self.assertEqual(len(w.view.get_children()), 0)
        text = self.page(w)
        self.assertIn("a      │  long\nthree  │  2\n", text)
        # the links and the tasks are still where they are seen
        self.assertEqual([text[a:z] for a, z, _url in w.links], ["link%d" % n for n in range(120)])
        self.assertEqual({text[at] for at, _origin in w.tasks}, {text[w.tasks[0][0]]})
        self.assertTrue(text[w.tasks[-1][0]:].endswith(" task\n\n"))
        w._tick(w.tasks[-1][1])
        self.assertTrue(w.text().endswith("- [x] task\n\n"))

    def test_pressed(self):
        w = app.window(self.file("a.md", "one\n"))
        w.set_mode(False)
        until(lambda: False, 600)
        tool = next(b for b in walk(w.tools) if type(b) is Gtk.Button)
        for b in (tool, w.header.get_children()[0], w.pencil):     # the pencil is on the accent
            hover = look(b, Gtk.StateFlags.PRELIGHT)
            self.assertNotEqual(look(b, Gtk.StateFlags.PRELIGHT | Gtk.StateFlags.ACTIVE), hover)


unittest.main()
