"""Tests for Ralph Elasticsearch LRS backend."""

import logging
import re

import pytest
from elastic_transport import ApiResponseMeta
from elasticsearch import ApiError
from elasticsearch.helpers import bulk

from ralph.backends.lrs.base import RalphStatementsQuery
from ralph.backends.lrs.es import ESLRSBackend
from ralph.exceptions import BackendException

from tests.fixtures.backends import ES_TEST_FORWARDING_INDEX, ES_TEST_INDEX
from tests.helpers import mock_statement


def test_backends_lrs_es_default_instantiation(monkeypatch, fs):
    """Test the `ESLRSBackend` default instantiation."""
    fs.create_file(".env")
    monkeypatch.delenv("RALPH_BACKENDS__LRS__ES__DEFAULT_INDEX", raising=False)
    backend = ESLRSBackend()
    assert backend.settings.DEFAULT_INDEX == "statements"

    monkeypatch.setenv("RALPH_BACKENDS__LRS__ES__DEFAULT_INDEX", "foo")
    backend = ESLRSBackend()
    assert backend.settings.DEFAULT_INDEX == "foo"


@pytest.mark.parametrize(
    "params,expected_query",
    [
        # 0. Default query.
        (
            {},
            {
                "pit": {"id": None, "keep_alive": None},
                "q": None,
                "query": {"match_all": {}},
                "search_after": None,
                "size": 0,
                "sort": [{"timestamp": {"order": "desc"}}],
                "track_total_hits": False,
            },
        ),
        # 1. Query by statementId.
        (
            {"statementId": "statementId"},
            {
                "pit": {"id": None, "keep_alive": None},
                "q": None,
                "query": {"bool": {"filter": [{"term": {"_id": "statementId"}}]}},
                "search_after": None,
                "size": 0,
                "sort": [{"timestamp": {"order": "desc"}}],
                "track_total_hits": False,
            },
        ),
        # 2. Query by statementId and agent with mbox IFI.
        (
            {"statementId": "statementId", "agent": {"mbox": "mailto:foo@bar.baz"}},
            {
                "pit": {"id": None, "keep_alive": None},
                "q": None,
                "query": {
                    "bool": {
                        "filter": [
                            {"term": {"_id": "statementId"}},
                            {"term": {"actor.mbox.keyword": "mailto:foo@bar.baz"}},
                        ]
                    }
                },
                "search_after": None,
                "size": 0,
                "sort": [{"timestamp": {"order": "desc"}}],
                "track_total_hits": False,
            },
        ),
        # 3. Query by statementId and agent with mbox_sha1sum IFI.
        (
            {
                "statementId": "statementId",
                "agent": {"mbox_sha1sum": "a7a5b7462b862c8c8767d43d43e865ffff754a64"},
            },
            {
                "pit": {"id": None, "keep_alive": None},
                "q": None,
                "query": {
                    "bool": {
                        "filter": [
                            {"term": {"_id": "statementId"}},
                            {
                                "term": {
                                    "actor.mbox_sha1sum.keyword": (
                                        "a7a5b7462b862c8c8767d43d43e865ffff754a64"
                                    )
                                }
                            },
                        ]
                    }
                },
                "search_after": None,
                "size": 0,
                "sort": [{"timestamp": {"order": "desc"}}],
                "track_total_hits": False,
            },
        ),
        # 4. Query by statementId and agent with openid IFI.
        (
            {
                "statementId": "statementId",
                "agent": {"openid": "http://toby.openid.example.org/"},
            },
            {
                "pit": {"id": None, "keep_alive": None},
                "q": None,
                "query": {
                    "bool": {
                        "filter": [
                            {"term": {"_id": "statementId"}},
                            {
                                "term": {
                                    "actor.openid.keyword": (
                                        "http://toby.openid.example.org/"
                                    )
                                }
                            },
                        ]
                    }
                },
                "search_after": None,
                "size": 0,
                "sort": [{"timestamp": {"order": "desc"}}],
                "track_total_hits": False,
            },
        ),
        # 5. Query by statementId and agent with account IFI.
        (
            {
                "statementId": "statementId",
                "agent": {
                    "account__home_page": "http://www.example.com",
                    "account__name": "13936749",
                },
            },
            {
                "pit": {"id": None, "keep_alive": None},
                "q": None,
                "query": {
                    "bool": {
                        "filter": [
                            {"term": {"_id": "statementId"}},
                            {
                                "bool": {
                                    "filter": [
                                        {
                                            "term": {
                                                "actor.account.name.keyword": (
                                                    "13936749"
                                                )
                                            }
                                        },
                                        {
                                            "term": {
                                                "actor.account.homePage.keyword": (
                                                    "http://www.example.com"
                                                )
                                            }
                                        },
                                    ]
                                }
                            },
                        ]
                    }
                },
                "search_after": None,
                "size": 0,
                "sort": [{"timestamp": {"order": "desc"}}],
                "track_total_hits": False,
            },
        ),
        # 6. Query by verb and activity.
        (
            {
                "verb": "http://adlnet.gov/expapi/verbs/attended",
                "activity": "http://www.example.com/meetings/34534",
            },
            {
                "pit": {"id": None, "keep_alive": None},
                "q": None,
                "query": {
                    "bool": {
                        "filter": [
                            {
                                "term": {
                                    "verb.id.keyword": (
                                        "http://adlnet.gov/expapi/verbs/attended"
                                    )
                                }
                            },
                            {
                                "term": {
                                    "object.id.keyword": (
                                        "http://www.example.com/meetings/34534"
                                    )
                                }
                            },
                        ]
                    }
                },
                "search_after": None,
                "size": 0,
                "sort": [{"timestamp": {"order": "desc"}}],
                "track_total_hits": False,
            },
        ),
        # 7. Query by timerange (with since/until).
        (
            {
                "since": "2021-06-24T00:00:20.194929+00:00",
                "until": "2023-06-24T00:00:20.194929+00:00",
            },
            {
                "pit": {"id": None, "keep_alive": None},
                "q": None,
                "query": {
                    "bool": {
                        "filter": [
                            {
                                "range": {
                                    "timestamp": {
                                        "gt": "2021-06-24T00:00:20.194929+00:00"
                                    }
                                }
                            },
                            {
                                "range": {
                                    "timestamp": {
                                        "lte": "2023-06-24T00:00:20.194929+00:00"
                                    }
                                }
                            },
                        ]
                    }
                },
                "search_after": None,
                "size": 0,
                "sort": [{"timestamp": {"order": "desc"}}],
                "track_total_hits": False,
            },
        ),
        # 8. Query with pagination and pit_id.
        (
            {"search_after": "1686557542970|0", "pit_id": "46ToAwMDaWR5BXV1a"},
            {
                "pit": {"id": "46ToAwMDaWR5BXV1a", "keep_alive": None},
                "q": None,
                "query": {"match_all": {}},
                "search_after": ["1686557542970", "0"],
                "size": 0,
                "sort": [{"timestamp": {"order": "desc"}}],
                "track_total_hits": False,
            },
        ),
        # 9. Query ignoring statement sort order.
        (
            {"ignore_order": True},
            {
                "pit": {"id": None, "keep_alive": None},
                "q": None,
                "query": {"match_all": {}},
                "search_after": None,
                "size": 0,
                "sort": "_shard_doc",
                "track_total_hits": False,
            },
        ),
        # 10. Query by agent with account IFI and related_agents.
        (
            {
                "agent": {
                    "account__home_page": "http://www.example.com",
                    "account__name": "13936749",
                },
                "related_agents": True,
            },
            {
                "pit": {"id": None, "keep_alive": None},
                "q": None,
                "query": {
                    "bool": {
                        "filter": [
                            {
                                "bool": {
                                    "should": [
                                        {
                                            "bool": {
                                                "filter": [
                                                    {
                                                        "term": {
                                                            "actor.account.name.keyword": (  # noqa: E501
                                                                "13936749"
                                                            )
                                                        }
                                                    },
                                                    {
                                                        "term": {
                                                            "actor.account.homePage.keyword": (  # noqa: E501
                                                                "http://www.example.com"
                                                            )
                                                        }
                                                    },
                                                ]
                                            }
                                        },
                                        {
                                            "bool": {
                                                "filter": [
                                                    {
                                                        "term": {
                                                            "object.account.name.keyword": (  # noqa: E501
                                                                "13936749"
                                                            )
                                                        }
                                                    },
                                                    {
                                                        "term": {
                                                            "object.account.homePage.keyword": (  # noqa: E501
                                                                "http://www.example.com"
                                                            )
                                                        }
                                                    },
                                                ]
                                            }
                                        },
                                        {
                                            "bool": {
                                                "filter": [
                                                    {
                                                        "term": {
                                                            "authority.account.name.keyword": (  # noqa: E501
                                                                "13936749"
                                                            )
                                                        }
                                                    },
                                                    {
                                                        "term": {
                                                            "authority.account.homePage.keyword": (  # noqa: E501
                                                                "http://www.example.com"
                                                            )
                                                        }
                                                    },
                                                ]
                                            }
                                        },
                                        {
                                            "bool": {
                                                "filter": [
                                                    {
                                                        "term": {
                                                            "context.instructor.account.name.keyword": (  # noqa: E501
                                                                "13936749"
                                                            )
                                                        }
                                                    },
                                                    {
                                                        "term": {
                                                            "context.instructor.account.homePage.keyword": (  # noqa: E501
                                                                "http://www.example.com"
                                                            )
                                                        }
                                                    },
                                                ]
                                            }
                                        },
                                        {
                                            "bool": {
                                                "filter": [
                                                    {
                                                        "term": {
                                                            "context.team.account.name.keyword": (  # noqa: E501
                                                                "13936749"
                                                            )
                                                        }
                                                    },
                                                    {
                                                        "term": {
                                                            "context.team.account.homePage.keyword": (  # noqa: E501
                                                                "http://www.example.com"
                                                            )
                                                        }
                                                    },
                                                ]
                                            }
                                        },
                                        {
                                            "bool": {
                                                "filter": [
                                                    {
                                                        "term": {
                                                            "object.actor.account.name.keyword": (  # noqa: E501
                                                                "13936749"
                                                            )
                                                        }
                                                    },
                                                    {
                                                        "term": {
                                                            "object.actor.account.homePage.keyword": (  # noqa: E501
                                                                "http://www.example.com"
                                                            )
                                                        }
                                                    },
                                                ]
                                            }
                                        },
                                        {
                                            "bool": {
                                                "filter": [
                                                    {
                                                        "term": {
                                                            "object.object.account.name.keyword": (  # noqa: E501
                                                                "13936749"
                                                            )
                                                        }
                                                    },
                                                    {
                                                        "term": {
                                                            "object.object.account.homePage.keyword": (  # noqa: E501
                                                                "http://www.example.com"
                                                            )
                                                        }
                                                    },
                                                ]
                                            }
                                        },
                                        {
                                            "bool": {
                                                "filter": [
                                                    {
                                                        "term": {
                                                            "object.context.instructor.account.name.keyword": (  # noqa: E501
                                                                "13936749"
                                                            )
                                                        }
                                                    },
                                                    {
                                                        "term": {
                                                            "object.context.instructor.account.homePage.keyword": (  # noqa: E501
                                                                "http://www.example.com"
                                                            )
                                                        }
                                                    },
                                                ]
                                            }
                                        },
                                        {
                                            "bool": {
                                                "filter": [
                                                    {
                                                        "term": {
                                                            "object.context.team.account.name.keyword": (  # noqa: E501
                                                                "13936749"
                                                            )
                                                        }
                                                    },
                                                    {
                                                        "term": {
                                                            "object.context.team.account.homePage.keyword": (  # noqa: E501
                                                                "http://www.example.com"
                                                            )
                                                        }
                                                    },
                                                ]
                                            }
                                        },
                                    ],
                                }
                            },
                        ]
                    }
                },
                "search_after": None,
                "size": 0,
                "sort": [{"timestamp": {"order": "desc"}}],
                "track_total_hits": False,
            },
        ),
        # 11. Query by agent with openid IFI and related_agents.
        (
            {
                "agent": {"openid": "http://toby.openid.example.org/"},
                "related_agents": True,
            },
            {
                "pit": {"id": None, "keep_alive": None},
                "q": None,
                "query": {
                    "bool": {
                        "filter": [
                            {
                                "bool": {
                                    "should": [
                                        {
                                            "term": {
                                                "actor.openid.keyword": (
                                                    "http://toby.openid.example.org/"
                                                )
                                            }
                                        },
                                        {
                                            "term": {
                                                "object.openid.keyword": (
                                                    "http://toby.openid.example.org/"
                                                )
                                            }
                                        },
                                        {
                                            "term": {
                                                "authority.openid.keyword": (
                                                    "http://toby.openid.example.org/"
                                                )
                                            }
                                        },
                                        {
                                            "term": {
                                                "context.instructor.openid.keyword": (
                                                    "http://toby.openid.example.org/"
                                                )
                                            }
                                        },
                                        {
                                            "term": {
                                                "context.team.openid.keyword": (
                                                    "http://toby.openid.example.org/"
                                                )
                                            }
                                        },
                                        {
                                            "term": {
                                                "object.actor.openid.keyword": (
                                                    "http://toby.openid.example.org/"
                                                )
                                            }
                                        },
                                        {
                                            "term": {
                                                "object.object.openid.keyword": (
                                                    "http://toby.openid.example.org/"
                                                )
                                            }
                                        },
                                        {
                                            "term": {
                                                "object.context.instructor.openid.keyword": (  # noqa: E501
                                                    "http://toby.openid.example.org/"
                                                )
                                            }
                                        },
                                        {
                                            "term": {
                                                "object.context.team.openid.keyword": (
                                                    "http://toby.openid.example.org/"
                                                )
                                            }
                                        },
                                    ],
                                }
                            },
                        ]
                    }
                },
                "search_after": None,
                "size": 0,
                "sort": [{"timestamp": {"order": "desc"}}],
                "track_total_hits": False,
            },
        ),
        # 14. Query by Authority with openid IFI.
        (
            {
                "authority": {"openid": "http://toby.openid.example.org/"},
            },
            {
                "pit": {"id": None, "keep_alive": None},
                "q": None,
                "query": {
                    "bool": {
                        "filter": [
                            {
                                "term": {
                                    "authority.openid.keyword": (
                                        "http://toby.openid.example.org/"
                                    )
                                }
                            },
                        ]
                    }
                },
                "search_after": None,
                "size": 0,
                "sort": [{"timestamp": {"order": "desc"}}],
                "track_total_hits": False,
            },
        ),
        # 15. Query by Authority with multiple openid IFI.
        (
            {
                "authority": [
                    {"openid": "http://toby.openid.example.org/"},
                    {"openid": "http://alex.openid.example.org/"},
                ]
            },
            {
                "pit": {"id": None, "keep_alive": None},
                "q": None,
                "query": {
                    "bool": {
                        "filter": [
                            {
                                "bool": {
                                    "should": [
                                        {
                                            "term": {
                                                "authority.openid.keyword": (
                                                    "http://toby.openid.example.org/"
                                                )
                                            },
                                        },
                                        {
                                            "term": {
                                                "authority.openid.keyword": (
                                                    "http://alex.openid.example.org/"
                                                )
                                            }
                                        },
                                    ]
                                },
                            },
                        ]
                    }
                },
                "search_after": None,
                "size": 0,
                "sort": [{"timestamp": {"order": "desc"}}],
                "track_total_hits": False,
            },
        ),
    ],
)
def test_backends_lrs_es_query_statements_query(
    params, expected_query, es_lrs_backend, monkeypatch
):
    """Test the `ESLRSBackend.query_statements` method, given valid statement
    parameters, should produce the expected Elasticsearch query.
    """

    def mock_read(query, target, chunk_size):
        """Mock the `ESLRSBackend.read` method."""
        assert query.model_dump() == expected_query
        assert chunk_size == expected_query.get("size")
        query.pit.id = "foo_pit_id"
        query.search_after = ["bar_search_after", "baz_search_after"]
        return []

    backend = es_lrs_backend()
    monkeypatch.setattr(backend, "read", mock_read)
    result = backend.query_statements(RalphStatementsQuery.model_construct(**params))
    assert not result.statements
    assert result.pit_id == "foo_pit_id"
    assert result.search_after == "bar_search_after|baz_search_after"

    backend.close()


def test_backends_lrs_es_query_statements(es, es_lrs_backend):
    """Test the `ESLRSBackend.query_statements` method, given a query,
    should return matching statements.
    """
    # Create a custom index
    custom_target = "custom-target"
    es.indices.create(index=custom_target)

    # Instantiate ESLRSBackend.
    backend = es_lrs_backend()
    # Insert documents into default target.
    documents_default = [{"id": "2", "timestamp": "2023-06-24T00:00:20.194929+00:00"}]
    assert backend.write(documents_default) == 1
    # Insert documents into custom target.
    documents_custom = [{"id": "3", "timestamp": "2023-05-25T00:00:20.194929+00:00"}]
    assert backend.write(documents_custom, target=custom_target) == 1

    # Check the expected search query results.
    result = backend.query_statements(RalphStatementsQuery.model_construct(limit=10))
    assert result.statements == documents_default
    assert re.match(r"[0-9]+\|0", result.search_after)

    # Check the expected search query results on custom target.
    result = backend.query_statements(
        RalphStatementsQuery.construct(limit=10), target=custom_target
    )
    assert result.statements == documents_custom
    assert re.match(r"[0-9]+\|0", result.search_after)

    es.indices.delete(index=custom_target)
    backend.close()


def test_backends_lrs_es_query_statements_with_search_query_failure(
    es, es_lrs_backend, monkeypatch, caplog
):
    """Test the `ESLRSBackend.query_statements`, given a search query failure, should
    raise a `BackendException` and log the error.
    """

    def mock_read(**_):
        """Mock the Elasticsearch.read method."""
        raise BackendException("Query error")

    backend = es_lrs_backend()
    monkeypatch.setattr(backend, "read", mock_read)

    msg = "Query error"
    with pytest.raises(BackendException, match=msg):
        with caplog.at_level(logging.ERROR):
            backend.query_statements(RalphStatementsQuery.model_construct())

    assert (
        "ralph.backends.lrs.es",
        logging.ERROR,
        "Failed to read from Elasticsearch",
    ) in caplog.record_tuples

    backend.close()


def test_backends_lrs_es_query_statements_by_ids_with_search_query_failure(
    es, es_lrs_backend, monkeypatch, caplog
):
    """Test the `ESLRSBackend.query_statements_by_ids` method, given a search query
    failure, should raise a `BackendException` and log the error.
    """

    def mock_mget(**_):
        """Mock the Elasticsearch.mget method."""
        raise ApiError("Query error", ApiResponseMeta(*([None] * 5)), None)

    backend = es_lrs_backend()
    monkeypatch.setattr(backend.client, "mget", mock_mget)

    msg = r"Failed to mget Elasticsearch documents: ApiError\(None, 'Query error'\)"
    with pytest.raises(BackendException, match=msg):
        with caplog.at_level(logging.ERROR):
            list(backend.query_statements_by_ids(["1"]))

    assert (
        "ralph.backends.lrs.es",
        logging.ERROR,
        "Failed to read from Elasticsearch",
    ) in caplog.record_tuples

    backend.close()


def test_backends_lrs_es_query_statements_by_ids_with_multiple_indexes(
    es, es_forwarding, es_lrs_backend
):
    """Test the `ESLRSBackend.query_statements_by_ids` method, given a valid search
    query, should execute the query only on the specified index and return the
    expected results.
    """

    # Insert documents.
    index_1_document = {"_index": ES_TEST_INDEX, "_id": "1", "_source": {"id": "1"}}
    index_2_document = {
        "_index": ES_TEST_FORWARDING_INDEX,
        "_id": "2",
        "_source": {"id": "2"},
    }
    bulk(es, [index_1_document])
    bulk(es_forwarding, [index_2_document])

    # As we bulk insert documents, the index needs to be refreshed before making
    # queries.
    es.indices.refresh(index=ES_TEST_INDEX)
    es_forwarding.indices.refresh(index=ES_TEST_FORWARDING_INDEX)

    # Instantiate ESLRSBackends.
    backend_1 = es_lrs_backend(index=ES_TEST_INDEX)
    backend_2 = es_lrs_backend(index=ES_TEST_FORWARDING_INDEX)

    # Check the expected search query results.
    index_1_document = {"id": "1"}
    index_2_document = {"id": "2"}
    assert list(backend_1.query_statements_by_ids(["1"])) == [index_1_document]
    assert not list(backend_1.query_statements_by_ids(["2"]))
    assert not list(backend_2.query_statements_by_ids(["1"]))
    assert list(backend_2.query_statements_by_ids(["2"])) == [index_2_document]

    # Check that backends can also read from another target
    assert list(
        backend_1.query_statements_by_ids(["2"], target=ES_TEST_FORWARDING_INDEX)
    ) == [index_2_document]
    assert list(backend_2.query_statements_by_ids(["1"], target=ES_TEST_INDEX)) == [
        index_1_document
    ]

    backend_1.close()
    backend_2.close()


def test_backends_lrs_es_write_flattens_extension_mappings(es, es_lrs_backend):
    """LRS writes must map xAPI ``extensions`` as flattened (no mapping explosion)."""
    backend = es_lrs_backend()
    statement = mock_statement()
    statement["context"] = {
        "extensions": {"https://example.com/ext": {"nested": "value"}}
    }
    assert backend.write([statement]) == 1
    es.indices.refresh(index=ES_TEST_INDEX)
    mapping = es.indices.get_mapping(index=ES_TEST_INDEX)
    properties = mapping[ES_TEST_INDEX]["mappings"].get("properties", {})
    extensions = (
        properties.get("context", {}).get("properties", {}).get("extensions", {})
    )
    assert extensions.get("type") == "flattened"
    backend.close()
