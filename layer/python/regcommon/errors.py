"""Error types. Step Functions matches the class names in Retry and Catch (ErrorEquals)."""
import functools

from botocore.exceptions import ClientError, ConnectionError, HTTPClientError


class TransientServiceError(Exception):
    """The operation may succeed if it is tried again (throttling, timeout...)."""


class PermanentServiceError(Exception):
    """Trying again does not help. The workflow goes directly to its failure path."""


class ConcurrentUpdateError(Exception):
    """Another request of the same student was committed after our schedule check."""


RETRYABLE_CODES = {
    "InternalServerError",
    "InternalError",
    "ProvisionedThroughputExceededException",
    "RequestLimitExceeded",
    "RequestTimeout",
    "ServiceUnavailable",
    "SlowDown",
    "ThrottlingException",
    "TransactionConflictException",
    "TransactionInProgressException",
}


def translate_aws_errors(handler):
    """Turn temporary AWS errors into TransientServiceError so that the workflow retries them."""

    @functools.wraps(handler)
    def wrapper(event, context):
        try:
            return handler(event, context)
        except ClientError as error:
            if error.response["Error"]["Code"] in RETRYABLE_CODES:
                raise TransientServiceError(str(error)) from error
            raise
        except (ConnectionError, HTTPClientError) as error:
            raise TransientServiceError(str(error)) from error

    return wrapper
