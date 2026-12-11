"""Clip GEM-15 COGs with GDAL, which reads only the blocks it needs over
HTTP range requests."""

import uuid

from osgeo import gdal

# Every GEM-15 cell sits on a 15 m grid in its UTM zone.
PIXEL_M = 15


def tags(version):
    """Attribution, and the version and vertical datum, so a file from one
    version is never mistaken for one from another."""
    return {
        'SOURCE': 'GEM-15 v{} (Google Research), '
                  'gs://climate-and-sustainability/{}'.format(
                      version.name, version.folder),
        'GEM15_VERSION': version.name,
        'VERTICAL_DATUM': '{} (EPSG:{})'.format(
            version.datum, version.datum_epsg),
        'LICENSE': 'CC-BY-4.0',
        'ATTRIBUTION': 'This dataset is produced by Google',
    }


class RasterError(Exception):
    pass


class Canceled(Exception):
    pass


GTIFF_OPTIONS = [
    'COMPRESS=DEFLATE',
    'PREDICTOR=3',
    'TILED=YES',
    'BIGTIFF=IF_SAFER',
]


def _callback(on_progress, is_canceled):
    def callback(complete, message, data):
        on_progress(complete)
        return 0 if is_canceled() else 1

    return callback


# Without these, GDAL lists the bucket folder before it opens each file,
# which triples the time of a small clip.
HTTP_OPTIONS = {
    'GDAL_DISABLE_READDIR_ON_OPEN': 'EMPTY_DIR',
    'GDAL_HTTP_MERGE_CONSECUTIVE_RANGES': 'YES',
}


def _set_http_options():
    """Set HTTP_OPTIONS for this thread; return what to restore."""
    previous = {}
    for key, value in HTTP_OPTIONS.items():
        previous[key] = gdal.GetThreadLocalConfigOption(key, None)
        gdal.SetThreadLocalConfigOption(key, value)
    return previous


def _restore(previous):
    for key, value in previous.items():
        gdal.SetThreadLocalConfigOption(key, value)


def _fail(what, is_canceled, error=None):
    """GDAL reports a failure by returning None, or by raising RuntimeError
    when anything in the process has called gdal.UseExceptions()."""
    if is_canceled():
        raise Canceled()
    raise RasterError(
        '{}: {}'.format(what, error or gdal.GetLastErrorMsg())
    )


def _band_one(url):
    """An in-memory VRT of band 1 of a COG. gdal.Warp's srcBands needs
    GDAL 3.7, and QGIS 3.38 can run on older."""
    path = '/vsimem/gem15_{}.vrt'.format(uuid.uuid4().hex)
    vrt = gdal.BuildVRT(path, ['/vsicurl/' + url], bandList=[1])
    if vrt is None:
        raise RuntimeError(gdal.GetLastErrorMsg() or url)
    vrt = None
    return path


def clip(urls, dest, dst_wkt, bounds, resolution, cutline_geojson,
         on_progress, is_canceled):
    """Write band 1 of every COG in urls into one raster on dest's grid.

    bounds and resolution are in the units of dst_wkt. The grid is aligned to
    multiples of resolution, so a clip in the cells' own UTM zone keeps their
    pixels as they are. cutline_geojson, in EPSG:4326, masks out what lies
    outside the polygons."""
    cutline = None
    sources = []
    if cutline_geojson is not None:
        cutline = '/vsimem/gem15_cutline_{}.geojson'.format(uuid.uuid4().hex)
        gdal.FileFromMemBuffer(cutline, cutline_geojson.encode('utf-8'))
    previous = _set_http_options()
    gdal.ErrorReset()
    try:
        for url in urls:
            sources.append(_band_one(url))
        out = gdal.Warp(
            dest,
            sources,
            options=gdal.WarpOptions(
                format='GTiff',
                dstSRS=dst_wkt,
                outputBounds=bounds,
                xRes=resolution,
                yRes=resolution,
                targetAlignedPixels=True,
                resampleAlg='bilinear',
                dstNodata=float('nan'),
                outputType=gdal.GDT_Float32,
                cutlineDSName=cutline,
                # The HTTP options are set for this thread only, and a warp
                # worker thread would read without them: twice as slow.
                multithread=False,
                creationOptions=GTIFF_OPTIONS,
                callback=_callback(on_progress, is_canceled),
            ),
        )
    except RuntimeError as e:
        _fail('Cannot clip GEM-15', is_canceled, e)
    finally:
        _restore(previous)
        for path in sources + ([cutline] if cutline else []):
            gdal.Unlink(path)
    if out is None:
        _fail('Cannot clip GEM-15', is_canceled)
    out = None


def difference(dsm_path, dtm_path, dest, on_progress, is_canceled):
    """Write dsm minus dtm. Both rasters must share one grid, as clip()
    makes them when given the same bounds, resolution and CRS."""
    dsm = _open(dsm_path)
    if dsm is None:
        raise RasterError('Cannot open {}'.format(dsm_path))
    vrt = (
        '<VRTDataset rasterXSize="{x}" rasterYSize="{y}">'
        '<SRS>{srs}</SRS><GeoTransform>{gt}</GeoTransform>'
        '<VRTRasterBand dataType="Float32" band="1" '
        'subClass="VRTDerivedRasterBand">'
        '<NoDataValue>nan</NoDataValue>'
        '<PixelFunctionType>diff</PixelFunctionType>'
        '<SimpleSource><SourceFilename relativeToVRT="0">{dsm}'
        '</SourceFilename><SourceBand>1</SourceBand></SimpleSource>'
        '<SimpleSource><SourceFilename relativeToVRT="0">{dtm}'
        '</SourceFilename><SourceBand>1</SourceBand></SimpleSource>'
        '</VRTRasterBand></VRTDataset>'
    ).format(
        x=dsm.RasterXSize,
        y=dsm.RasterYSize,
        srs=_xml(dsm.GetProjection()),
        gt=', '.join(repr(v) for v in dsm.GetGeoTransform()),
        dsm=_xml(dsm_path),
        dtm=_xml(dtm_path),
    )
    dsm = None
    gdal.ErrorReset()
    try:
        out = gdal.Translate(
            dest,
            gdal.Open(vrt),
            options=gdal.TranslateOptions(
                format='GTiff',
                creationOptions=GTIFF_OPTIONS,
                callback=_callback(on_progress, is_canceled),
            ),
        )
    except RuntimeError as e:
        _fail('Cannot compute the nDSM', is_canceled, e)
    if out is None:
        _fail('Cannot compute the nDSM', is_canceled)
    out = None


def _xml(text):
    return (
        text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
    )


def _open(path, mode=gdal.GA_ReadOnly):
    """The dataset, or None, whether or not GDAL exceptions are on."""
    try:
        return gdal.Open(path, mode)
    except RuntimeError:
        return None


def tag(path, description, version):
    """Write the attribution into the file, so it travels with the data."""
    ds = _open(path, gdal.GA_Update)
    if ds is None:
        return
    ds.SetMetadata(tags(version))
    ds.GetRasterBand(1).SetDescription(description)
    ds = None


def has_data(path):
    """Whether the raster has at least one pixel with a value."""
    ds = _open(path)
    if ds is None:
        return False
    gdal.PushErrorHandler('CPLQuietErrorHandler')
    try:
        low, high = ds.GetRasterBand(1).ComputeRasterMinMax(False)
    except (RuntimeError, TypeError):
        return False
    finally:
        gdal.PopErrorHandler()
    return low == low


def size(path):
    ds = _open(path)
    return (ds.RasterXSize, ds.RasterYSize) if ds is not None else (0, 0)
