import sqlite3
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import requests

import app as pixelfin
import fresh_jellyfin
import fresh_state


def view(item_id, kind, item_type="CollectionFolder", name=None):
    return {"Id": item_id, "Type": item_type, "CollectionType": kind, "Name": name or item_id}


class GroupedLibraryTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.addCleanup(self.conn.close)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys=ON")
        fresh_state.init_db(self.conn)
        self.conn.execute(
            "INSERT INTO servers (id, name, url, api_key, sync_user_id, created_at, updated_at) VALUES "
            "(1, 'Example', 'http://jellyfin.invalid', 'fake', 'selected', '', '')"
        )
        self.server = dict(self.conn.execute("SELECT * FROM servers").fetchone())
        self.physical = [
            view("movie-a", "movies"), view("movie-b", "movies"),
            view("tv-a", "tvshows"), view("mixed", None),
            view("excluded", "movies"), view("standalone", "movies", name="Movies"),
        ]
        self.views = self.physical.copy()
        self.config = {}
        self.items = {
            "movie-a": [{"Id": "one", "Type": "Movie", "Name": "Shared"},
                        {"Id": "two", "Type": "Movie", "Name": "Shared"}],
            "movie-b": [{"Id": "one", "Type": "Movie"}],
            "excluded": [{"Id": "excluded-film", "Type": "Movie"}],
            "standalone": [{"Id": "standalone-film", "Type": "Movie"}],
            "tv-a": [{"Id": "show", "Type": "Series"}],
            "mixed": [{"Id": "mixed-movie", "Type": "Movie"}, {"Id": "mixed-tv", "Type": "Series"}],
        }
        self.fail_member = None
        self.scanned = []
        self._mock("fresh_jellyfin.jellyfin_request", self._request)
        self._mock("generate_html.jellyfin_request", self._request)
        self._mock("fresh_jellyfin.find_image_tags", lambda *args, **kwargs: [])
        self._mock("fresh_jellyfin.get_series_seasons", lambda *args: [])
        pixelfin._fresh_sync_libraries(self.conn, self.server)

    def _mock(self, name, side_effect):
        mock = patch(name, side_effect=side_effect)
        mock.start()
        self.addCleanup(mock.stop)

    def _request(self, _session, method, url, _key, **_kwargs):
        self.assertEqual(method, "GET")
        parts = urlsplit(url)
        self.assertTrue(parts.path.startswith("/Users/selected"))
        route = parts.path.removeprefix("/Users/selected")
        if route == "/Views":
            value = {"Items": self.views}
        elif route == "/GroupingOptions":
            value = [{"Id": i["Id"]} for i in self.physical]
        elif route == "":
            value = {"Configuration": self.config}
        elif route == "/Items" and not parts.query:
            value = {"Items": self.physical}
        elif route == "/Items":
            params = parse_qs(parts.query)
            member = params["ParentId"][0]
            self.scanned.append(member)
            if member == self.fail_member:
                raise requests.Timeout()
            self.assertEqual(params["Recursive"], ["true"])
            kind = params["IncludeItemTypes"][0]
            self.assertEqual(params["CollapseBoxSetItems"], ["false"])
            value = {"Items": [item for item in self.items[member] if item["Type"] == kind]}
        elif route.startswith("/Items/"):
            item_id = route.split("/")[-1]
            value = next(item for items in self.items.values() for item in items if item["Id"] == item_id)
        else:
            self.fail(f"Unexpected request: {parts.path}")

        class Reply:
            def raise_for_status(self):
                pass

            def json(self):
                return value.copy() if isinstance(value, dict) else value

        return Reply()

    def group(self):
        self.config = {"GroupedFolders": ["MOVIE-A", "movie-b", "tv-a", "mixed", "excluded", "no-access"],
                       "MyMediaExcludes": ["excluded"]}
        self.views = [view("movies-view", "movies", "UserView", "Movies"),
                      view("tv-view", "tvshows", "UserView"), self.physical[-1]]
        pixelfin._fresh_sync_libraries(self.conn, self.server)

    def library(self, library_id):
        return self.conn.execute("SELECT * FROM libraries WHERE id = ?", (library_id,)).fetchone()

    def scan(self, library_id):
        return fresh_jellyfin.scan_library(self.conn, self.server, self.library(library_id))

    def item_ids(self, library_id):
        return {r[0] for r in self.conn.execute("SELECT id FROM media_items WHERE library_id=?", (library_id,))}

    def test_grouped_movies_and_tv_use_exact_visible_member_ids_and_keep_one_view(self):
        self.conn.execute("UPDATE libraries SET sort_order='title' WHERE id='movie-a'")
        self.scan("movie-a")
        self.group()
        self.assertEqual({i["id"] for i in pixelfin._fresh_libraries(self.conn, 1)},
                         {"movies-view", "tv-view", "standalone"})
        self.assertEqual(self.scan("movies-view")["items"], 3)
        self.assertEqual(self.scan("tv-view")["items"], 2)
        self.assertEqual(self.scan("standalone")["items"], 1)
        self.assertEqual(self.item_ids("movies-view"), {"one", "two", "mixed-movie"})
        self.assertEqual(self.item_ids("tv-view"), {"show", "mixed-tv"})
        self.assertEqual(self.item_ids("standalone"), {"standalone-film"})
        self.assertNotIn("excluded", self.scanned)
        self.assertNotIn("no-access", self.scanned)
        self.assertEqual(self.library("movie-a")["sort_order"], "title")
        self.assertEqual(fresh_jellyfin.scan_media_item(self.conn, self.server, self.library("movies-view"), "one")["item"], "one")
        self.assertEqual(self.item_ids("movies-view"), {"one", "two", "mixed-movie"})
        self.views = self.physical.copy()
        pixelfin._fresh_sync_libraries(self.conn, self.server)
        self.scan("movie-a")
        self.assertEqual(self.item_ids("movie-a"), {"one", "two"})
        self.assertEqual(self.library("movie-a")["sort_order"], "title")

    def test_failed_member_and_empty_group_preserve_saved_rows_images_and_counts(self):
        self.group()
        self.scan("movies-view")
        saved = self.item_ids("movies-view")
        image_count = self.conn.execute("SELECT COUNT(*) FROM item_images").fetchone()[0]
        for problem in ("timeout", "no-members", "empty"):
            with self.subTest(problem=problem):
                self.fail_member = "movie-b" if problem == "timeout" else None
                if problem == "no-members":
                    self.config["GroupedFolders"] = ["no-access"]
                elif problem == "empty":
                    self.config["GroupedFolders"] = ["movie-a", "movie-b"]
                    self.items["movie-a"] = self.items["movie-b"] = []
                with self.assertLogs(fresh_jellyfin.LOGGER, level="WARNING"):
                    with self.assertRaisesRegex(RuntimeError, "Saved scan data was kept"):
                        self.scan("movies-view")
                self.assertEqual(self.item_ids("movies-view"), saved)
                self.assertEqual(self.library("movies-view")["item_count"], 3)
                self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM item_images").fetchone()[0], image_count)


if __name__ == "__main__":
    unittest.main()
