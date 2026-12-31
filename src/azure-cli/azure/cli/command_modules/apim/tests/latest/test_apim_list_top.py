# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import unittest
from unittest import mock

from azure.core.paging import ItemPaged

from azure.cli.command_modules.apim.custom import apim_api_list, apim_api_schema_list


def _fake_list(items, requests):
    """Mimic an APIM list operation: `$top` sizes each page and a nextLink is returned while items remain."""
    def operation(*args, filter=None, skip=None, top=None, **kwargs):  # pylint: disable=redefined-builtin
        page_size = top or 100

        def get_next(link=None):
            start = (skip or 0) if link is None else int(link)
            requests.append(start)
            return start

        def extract_data(start):
            page = items[start:start + page_size]
            end = start + len(page)
            return (str(end) if end < len(items) else None), iter(page)

        return ItemPaged(get_next, extract_data)
    return operation


class TestApimListTop(unittest.TestCase):

    def setUp(self):
        self.items = ['item-{}'.format(i) for i in range(5)]
        self.requests = []
        self.client = mock.MagicMock()
        self.client.api.list_by_service.side_effect = _fake_list(self.items, self.requests)
        self.client.api_schema.list_by_api.side_effect = _fake_list(self.items, self.requests)

    def test_api_list_top_returns_at_most_top_items(self):
        result = apim_api_list(self.client, 'rg', 'svc', top=2)
        self.assertEqual(list(result), ['item-0', 'item-1'])
        self.assertEqual(self.requests, [0])
        self.assertEqual(self.client.api.list_by_service.call_args.kwargs['top'], 2)

    def test_api_list_top_with_skip(self):
        result = apim_api_list(self.client, 'rg', 'svc', top=2, skip=3)
        self.assertEqual(list(result), ['item-3', 'item-4'])

    def test_api_list_without_top_returns_everything(self):
        self.assertEqual(list(apim_api_list(self.client, 'rg', 'svc')), self.items)

    def test_api_schema_list_top_returns_at_most_top_items(self):
        result = apim_api_schema_list(self.client, 'rg', 'api', 'svc', top=1)
        self.assertEqual(list(result), ['item-0'])
        self.assertEqual(self.requests, [0])

    def test_api_schema_list_without_top_returns_everything(self):
        self.assertEqual(list(apim_api_schema_list(self.client, 'rg', 'api', 'svc')), self.items)


if __name__ == '__main__':
    unittest.main()
