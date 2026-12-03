"""Local reference server; debug/reloader disabled."""
import argparse
from .app import create_app


def main():
    parser = argparse.ArgumentParser(description='B04 C1 T03-T05 reference backend')
    parser.add_argument('--database', required=True, help='B04-local reference database file')
    parser.add_argument('--port', type=int, default=8000)
    parser.add_argument('--found-items', action='store_true', help='enable the found-item moderation routes')
    parser.add_argument('--moderator-user-id', action='append', default=[], help='trusted immutable user UUID')
    args = parser.parse_args()
    moderators = args.moderator_user_id if args.found_items or args.moderator_user_id else None
    app = create_app(database_path=args.database, moderator_ids=moderators)
    try:
        app.run(host='127.0.0.1', port=args.port, debug=False, use_reloader=False)
    finally:
        app.extensions['b04_reference_backend'].repository.close()


if __name__ == '__main__':
    main()
