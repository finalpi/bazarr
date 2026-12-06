# coding=utf-8

import os

from flask_restx import Resource, Namespace, reqparse, fields, marshal

from app.database import TableMovies, database, select, get_subtitles
from utilities.path_mappings import path_mappings
from app.get_providers import get_providers
from subtitles.manual import manual_search, movie_manually_download_specific_subtitle, validate_manual_search_options, clear_manual_rejection
from app.config import settings
from app.jobs_queue import jobs_queue
from subtitles.indexer.movies import store_subtitles_movie, list_missing_subtitles_movies

from ..utils import authenticate


api_ns_providers_movies = Namespace('Providers Movies', description='List and download movies subtitles manually')


@api_ns_providers_movies.route('providers/movies')
class ProviderMovies(Resource):
    get_request_parser = reqparse.RequestParser()
    get_request_parser.add_argument('radarrid', type=int, required=True, help='Movie ID')
    get_request_parser.add_argument('keyword', type=str, location='args', required=False,
                                    help='Optional search keyword, up to 200 characters')
    get_request_parser.add_argument('providers', type=str, action='append', location='args', required=False,
                                    help='Enabled subtitle providers to search (repeat for multiple providers)')

    rejection_model = api_ns_providers_movies.model('ProvidersMovieRejection', {
        'id': fields.Integer(), 'reason': fields.String(), 'detail': fields.String(),
        'member': fields.String(), 'timestamp': fields.String(),
    })
    get_response_model = api_ns_providers_movies.model('ProviderMoviesGetResponse', {
        'dont_matches': fields.List(fields.String),
        'forced': fields.String(),
        'hearing_impaired': fields.String(),
        'language': fields.String(),
        'matches': fields.List(fields.String),
        'original_format': fields.String(),
        'orig_score': fields.Integer(),
        'provider': fields.String(),
        'release_info': fields.List(fields.String),
        'tags': fields.List(fields.String),
        'rejected': fields.Boolean(default=False),
        'rejection': fields.Nested(rejection_model, allow_null=True),
        'score': fields.Integer(),
        'score_without_hash': fields.Integer(),
        'subtitle': fields.String(),
        'uploader': fields.String(),
        'url': fields.String(),
        'verification_url': fields.String(),
    })

    @authenticate
    @api_ns_providers_movies.response(401, 'Not Authenticated')
    @api_ns_providers_movies.response(400, 'Invalid search options')
    @api_ns_providers_movies.response(404, 'Movie not found')
    @api_ns_providers_movies.response(500, 'Custom error messages')
    @api_ns_providers_movies.doc(parser=get_request_parser)
    def get(self):
        """Search manually for a movie subtitles"""
        args = self.get_request_parser.parse_args()
        radarrId = args.get('radarrid')
        try:
            keyword, providers_list = validate_manual_search_options(
                args.get('keyword'), args.get('providers'), get_providers())
        except ValueError as error:
            return str(error), 400
        stmt = select(TableMovies.title,
                      TableMovies.path,
                      TableMovies.sceneName,
                      TableMovies.profileId,
                      TableMovies.missing_subtitles) \
            .where(TableMovies.radarrId == radarrId)
        movieInfo = database.execute(stmt).first()

        previously_indexed_subtitles = get_subtitles(radarr_id=radarrId)

        if not movieInfo:
            return 'Movie not found', 404
        elif not len(previously_indexed_subtitles) or \
                any([not x['embedded_track_id'] for x in previously_indexed_subtitles if not x['path']]):
            # subtitles indexing for this movie might be incomplete, we'll do it again
            store_subtitles_movie(radarrId)
            movieInfo = database.execute(stmt).first()
        elif movieInfo.missing_subtitles is None:
            # missing subtitles calculation for this movie is incomplete, we'll do it again
            list_missing_subtitles_movies(no=radarrId)
            movieInfo = database.execute(stmt).first()

        title = movieInfo.title
        moviePath = path_mappings.path_replace_movie(movieInfo.path)

        if not os.path.exists(moviePath):
            return 'Movie file not found. Path mapping issue?', 500

        sceneName = movieInfo.sceneName or "None"
        profileId = movieInfo.profileId

        data = manual_search(moviePath, profileId, providers_list, sceneName, title, 'movie', keyword=keyword)
        if isinstance(data, str):
            return data, 500
        return marshal(data, self.get_response_model, envelope='data')

    post_request_parser = reqparse.RequestParser()
    post_request_parser.add_argument('radarrid', type=int, required=True, help='Movie ID')
    post_request_parser.add_argument('hi', type=str, required=True, help='HI subtitles from ["True", "False"]')
    post_request_parser.add_argument('forced', type=str, required=True, help='Forced subtitles from ["True", "False"]')
    post_request_parser.add_argument('original_format', type=str, required=True,
                                     help='Use original subtitles format from ["True", "False"]')
    post_request_parser.add_argument('provider', type=str, required=True, help='Provider name')
    post_request_parser.add_argument('subtitle', type=str, required=True, help='Subtitle ID as returned by GET')

    @authenticate
    @api_ns_providers_movies.doc(parser=post_request_parser)
    @api_ns_providers_movies.response(204, 'Success')
    @api_ns_providers_movies.response(401, 'Not Authenticated')
    @api_ns_providers_movies.response(404, 'Movie not found')
    @api_ns_providers_movies.response(500, 'Custom error messages')
    def post(self):
        """Manually download a movie subtitles"""
        args = self.post_request_parser.parse_args()

        movie_manually_download_specific_subtitle(radarr_id=args.get('radarrid'),
                                                  hi=args.get('hi').capitalize(),
                                                  forced=args.get('forced').capitalize(),
                                                  use_original_format=args.get('original_format').capitalize(),
                                                  selected_provider=args.get('provider'),
                                                  subtitle=args.get('subtitle'),
                                                  job_id=None)

        return '', 204

    delete_request_parser = reqparse.RequestParser()
    delete_request_parser.add_argument('radarrid', type=int, required=True, help='Media ID')
    delete_request_parser.add_argument('subtitle', type=str, required=True, help='Candidate cache UUID')

    @authenticate
    @api_ns_providers_movies.doc(parser=delete_request_parser)
    @api_ns_providers_movies.response(204, 'Rejection cleared; search again before downloading')
    @api_ns_providers_movies.response(400, 'Candidate belongs to different media')
    @api_ns_providers_movies.response(404, 'Candidate cache expired')
    def delete(self):
        """Allow retrying this rejected candidate without starting a download."""
        args = self.delete_request_parser.parse_args()
        return clear_manual_rejection('movie', args.get('radarrid'), args.get('subtitle'))
