# The class names are used in Retry and Catch in the workflow files.
import functools

from botocore.exceptions import ClientError, ConnectionError, HTTPClientError


class TransientServiceError(Exception):
    pass


class PermanentServiceError(Exception):
    pass


class ConcurrentUpdateError(Exception):
    pass  # the student's schedule changed after check_schedule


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
