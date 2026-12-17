import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import generate_html


class FakeResponse:
    def __init__(self, items):
        self.items = items

    def raise_for_status(self):
        pass

    def json(self):
        return {"Items": self.items}


class MovieDiscoveryTests(unittest.TestCase):
    def test_movie_scan_finds_nested_grouped_and_collection_movies_without_merging_distinct_ids(self):
        shared_provider = {"Tmdb": "42"}
        pages = [
            [
                {"Id": "single", "Type": "Movie", "Name": "Single"},
                {"Id": "nested", "Type": "Movie", "Name": "Nested"},
                {"Id": "grouped", "Type": "Movie", "Name": "Cut", "MediaSources": [{"Id": "theatrical"}, {"Id": "director"}]},
                {"Id": "collection", "Type": "Movie", "Name": "In a collection"},
                {"Id": "same-a", "Type": "Movie", "Name": "Same title", "ProviderIds": shared_provider},
                {"Id": "folder", "Type": "Folder", "Name": "Folder"},
            ],
            [
                {"Id": "same-b", "Type": "Movie", "Name": "Same title", "ProviderIds": shared_provider},
                {"Id": "grouped", "Type": "Movie", "Name": "Cut"},
            ],
        ]
        requests = []

        def fake_request(_session, _method, url, _key, **_kwargs):
            query = parse_qs(urlsplit(url).query)
            requests.append(query)
            self.assertEqual(query["Recursive"], ["true"])
            self.assertEqual(query["IncludeItemTypes"], ["Movie"])
            self.assertEqual(query["CollapseBoxSetItems"], ["false"])
            return FakeResponse(pages[int(query["StartIndex"][0]) // 6])

        with patch.object(generate_html, "jellyfin_request", side_effect=fake_request):
            with patch.object(generate_html, "_get_session", return_value=object()):
                items = generate_html.get_library_items_iter("http://jellyfin.invalid", "fake", "user", "library", "movies", recursive=True, page_size=6)
                self.assertEqual([item["Id"] for item in items], ["single", "nested", "grouped", "collection", "same-a", "same-b", "grouped"])

        # The public collector keeps Jellyfin's grouped item as one movie, and
        # retains distinct items even when their title and provider ID match.
        with patch.object(generate_html, "get_library_items_iter", return_value=iter([*pages[0], *pages[1]])) as iterator:
            result = generate_html.get_library_items("http://jellyfin.invalid", "fake", "user", "library", "movies")
        self.assertEqual([item["Id"] for item in result if item["Type"] == "Movie"], ["single", "nested", "grouped", "collection", "same-a", "same-b"])
        self.assertTrue(iterator.call_args.kwargs["recursive"])
        self.assertEqual(len(requests), 2)

    def test_non_movie_libraries_keep_nonrecursive_query_and_existing_filter(self):
        queries = []

        def fake_request(_session, _method, url, _key, **_kwargs):
            queries.append(parse_qs(urlsplit(url).query))
            return FakeResponse([{"Id": "series", "Type": "Series"}, {"Id": "movie", "Type": "Movie"}])

        with patch.object(generate_html, "jellyfin_request", side_effect=fake_request):
            with patch.object(generate_html, "_get_session", return_value=object()):
                result = generate_html.get_library_items("http://jellyfin.invalid", "fake", "user", "library", "tvshows")
        self.assertEqual([item["Id"] for item in result], ["series"])
        self.assertEqual(queries[0]["Recursive"], ["false"])
        self.assertNotIn("IncludeItemTypes", queries[0])
        self.assertNotIn("CollapseBoxSetItems", queries[0])


if __name__ == "__main__":
    unittest.main()
