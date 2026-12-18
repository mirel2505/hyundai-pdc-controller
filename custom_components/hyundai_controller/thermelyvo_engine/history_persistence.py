"""Transactional room history and configuration-epoch isolation."""
from copy import deepcopy
from math import ceil, isfinite

from .history import SAMPLE_SECONDS, record_samples
from .daily_temperature import archive_days


def valid_timestamp(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value)


async def save_sample(store, data, saved_hash, since, current_hash, timestamp, values, *, archive=None, configuration_audit=None, epoch_hash=None, preserve_epoch=False):
    """Publish the returned snapshot only after saving succeeds.

    ``preserve_epoch`` is set when only a temperature sensor was swapped:
    the instrument changed, not the house, so the evidence epoch (and with
    it the balancing cycle and its validated nights) is kept while the
    stored configuration hash moves to the new sensor identity.
    """
    if not valid_timestamp(timestamp):
        raise ValueError('invalid_timestamp')
    daily = archive_days(archive, data, saved_hash, since, timestamp) if archive is not None else None
    if not valid_timestamp(since) or (saved_hash != current_hash and not preserve_epoch):
        since = timestamp
        epoch_hash = current_hash
    prospective = deepcopy(data)
    record_samples(prospective, timestamp, values)
    result = {'rooms': prospective, 'configuration_hash': current_hash,
              'configuration_since': since,
              'configuration_epoch_hash': epoch_hash if isinstance(epoch_hash,str) and epoch_hash else current_hash}
    if daily is not None:
        result['daily_archive'] = daily
    if configuration_audit is not None:
        result['configuration_audit'] = deepcopy(configuration_audit)
    await store.async_save(deepcopy(result))
    return result


def current_series(data, saved_hash, since, current_hash):
    """Exclude older configurations, including the ambiguous transition slot."""
    if saved_hash != current_hash or not valid_timestamp(since):
        return {}
    first = ceil(since / SAMPLE_SECONDS) * SAMPLE_SECONDS
    return {room: {key: value for key, value in series.items() if int(key) >= first}
            for room, series in data.items()}
