"""
InstaAgent Web Dashboard
Flask app providing Notion-style view of saved Instagram content.
"""
import csv
import io
import json
import os
from datetime import datetime
from flask import Flask, jsonify, render_template, request, redirect, url_for, Response, abort
from instaagent.config import Config
from instaagent.database import Database

# Static fallback icons used before the DB is available
_FALLBACK_ICONS = {
    'ai_tools': '🤖',
    'wishlist':  '🛒',
    'quotes':    '💬',
    'food':      '🍽️',
    'travel':    '✈️',
    'custom':    '📦',
}


def _build_folder_icons(db: "Database") -> dict:
    """Build {slug: icon_emoji} from agent_definitions, falling back to static map."""
    try:
        defs = db.get_agent_definitions()
        return {d["slug"]: d.get("icon_emoji", "📁") for d in defs}
    except Exception:
        return dict(_FALLBACK_ICONS)


# Module-level alias kept for backward compat with templates that import it directly
FOLDER_ICONS = _FALLBACK_ICONS


def _get_db(app: Flask) -> Database:
    """Retrieve the Database instance stored in app config."""
    return app.config['db']


def create_app(config: Config, db: Database) -> Flask:
    """Create and configure the Flask app."""
    app = Flask(
        __name__,
        template_folder='templates',
        static_folder='static',
    )
    app.config['SECRET_KEY'] = 'instaagent-local-dashboard'
    app.config['db'] = db
    app.config['ia_config'] = config

    # ------------------------------------------------------------------
    # Jinja2 helpers
    # ------------------------------------------------------------------

    @app.template_filter('tojson')
    def tojson_filter(value, indent=None):
        return json.dumps(value, indent=indent, ensure_ascii=False)

    @app.context_processor
    def inject_globals():
        """Make folder_icons and agent_defs available in all templates."""
        database = _get_db(app)
        icons = _build_folder_icons(database)
        try:
            agent_defs = database.get_agent_definitions()
        except Exception:
            agent_defs = []
        return {'folder_icons': icons, 'agent_defs': agent_defs}

    # ------------------------------------------------------------------
    # Page Routes
    # ------------------------------------------------------------------

    @app.route('/')
    def index():
        """Main dashboard page."""
        database = _get_db(app)

        current_folder = request.args.get('folder', '').strip() or None
        search_query = request.args.get('search', '').strip() or None
        view = request.args.get('view', 'table')

        folders = database.get_folders()
        stats = database.get_stats()

        # Resolve display name / icon for the active folder
        current_folder_name = None
        current_folder_icon = None
        if current_folder:
            for f in folders:
                if f['name'] == current_folder:
                    current_folder_name = f['display_name']
                    current_folder_icon = f['icon']
                    break
            # Fallback if folder not in DB yet
            if not current_folder_name:
                current_folder_name = current_folder.replace('_', ' ').title()
                current_folder_icon = FOLDER_ICONS.get(current_folder, '📁')

        return render_template(
            'index.html',
            folders=folders,
            stats=stats,
            current_folder=current_folder,
            current_folder_name=current_folder_name,
            current_folder_icon=current_folder_icon,
            search_query=search_query,
            view=view,
        )

    @app.route('/item/<int:item_id>')
    def item_detail(item_id):
        """Item detail page."""
        database = _get_db(app)

        item = database.get_item(item_id)
        if item is None:
            abort(404)

        processing_log = database.get_processing_log(item_id)
        folders = database.get_folders()
        stats = database.get_stats()

        # Resolve current folder context for sidebar highlighting
        current_folder = item.get('folder')

        return render_template(
            'item.html',
            item=item,
            processing_log=processing_log,
            folders=folders,
            stats=stats,
            current_folder=current_folder,
            search_query=None,
            folder_icons=FOLDER_ICONS,
        )

    # ------------------------------------------------------------------
    # API Routes
    # ------------------------------------------------------------------

    @app.route('/api/items')
    def api_items():
        """
        GET /api/items
        Query params: folder, search, limit (default 50), offset (default 0)
        Returns: {'items': [...], 'total': int, 'has_more': bool}
        """
        database = _get_db(app)

        folder = request.args.get('folder', '').strip() or None
        search = request.args.get('search', '').strip() or None

        try:
            limit = max(1, min(200, int(request.args.get('limit', 50))))
        except (ValueError, TypeError):
            limit = 50

        try:
            offset = max(0, int(request.args.get('offset', 0)))
        except (ValueError, TypeError):
            offset = 0

        # Fetch one extra to detect whether more pages exist
        items = database.get_items(
            folder=folder,
            status='active',
            limit=limit + 1,
            offset=offset,
            search=search,
        )
        has_more = len(items) > limit
        if has_more:
            items = items[:limit]

        # Compute total for pagination display
        total_items = database.get_items(
            folder=folder,
            status='active',
            limit=100_000,
            offset=0,
            search=search,
        )
        total = len(total_items)

        return jsonify({'items': items, 'total': total, 'has_more': has_more})

    @app.route('/api/items/<int:item_id>', methods=['GET', 'PUT', 'DELETE'])
    def api_item(item_id):
        """
        GET: Return single item JSON
        PUT: Update item fields. Returns {'success': True, 'item': updated}
        DELETE: Soft delete. Returns {'success': True}
        """
        database = _get_db(app)

        if request.method == 'GET':
            item = database.get_item(item_id)
            if item is None:
                return jsonify({'error': 'Not found'}), 404
            return jsonify(item)

        elif request.method == 'PUT':
            item = database.get_item(item_id)
            if item is None:
                return jsonify({'error': 'Not found'}), 404

            data = request.get_json(silent=True) or {}

            allowed_fields = {'title', 'description', 'folder', 'tags', 'status'}
            updates = {k: v for k, v in data.items() if k in allowed_fields}

            if not updates:
                return jsonify({'success': False, 'error': 'No valid fields to update'}), 400

            # Normalise tags: accept comma-separated string or list
            if 'tags' in updates:
                raw_tags = updates['tags']
                if isinstance(raw_tags, str):
                    updates['tags'] = [t.strip() for t in raw_tags.split(',') if t.strip()]
                elif isinstance(raw_tags, list):
                    updates['tags'] = [str(t).strip() for t in raw_tags if str(t).strip()]

            success = database.update_item(item_id, **updates)
            if not success:
                return jsonify({'success': False, 'error': 'Update failed'}), 500

            updated_item = database.get_item(item_id)
            return jsonify({'success': True, 'item': updated_item})

        elif request.method == 'DELETE':
            item = database.get_item(item_id)
            if item is None:
                return jsonify({'error': 'Not found'}), 404

            success = database.delete_item(item_id)
            if not success:
                return jsonify({'success': False, 'error': 'Delete failed'}), 500

            return jsonify({'success': True})

    @app.route('/api/folders')
    def api_folders():
        """Return list of folders with item counts."""
        database = _get_db(app)
        folders = database.get_folders()
        return jsonify({'folders': folders})

    @app.route('/api/stats')
    def api_stats():
        """Return dashboard statistics."""
        database = _get_db(app)
        stats = database.get_stats()
        return jsonify(stats)

    @app.route('/api/tags')
    def api_tags():
        """Return all tags with counts."""
        database = _get_db(app)
        tags = database.get_all_tags()
        return jsonify({'tags': tags})

    # ------------------------------------------------------------------
    # Export Routes
    # ------------------------------------------------------------------

    @app.route('/export')
    def export_csv():
        """
        Export items as CSV.
        Query param: folder (optional)
        Returns CSV file download.
        """
        database = _get_db(app)
        folder = request.args.get('folder', '').strip() or None

        items = database.get_items(
            folder=folder,
            status='active',
            limit=100_000,
            offset=0,
        )

        output = io.StringIO()
        writer = csv.DictWriter(
            output,
            fieldnames=['id', 'title', 'folder', 'source_url', 'username',
                        'media_type', 'created_at', 'tags', 'description'],
            extrasaction='ignore',
            lineterminator='\n',
        )
        writer.writeheader()
        for item in items:
            row = dict(item)
            # Flatten tags list to a comma-separated string
            tags = row.get('tags', [])
            if isinstance(tags, list):
                row['tags'] = ', '.join(tags)
            writer.writerow(row)

        csv_content = output.getvalue()
        timestamp = datetime.utcnow().strftime('%Y%m%d_%H%M%S')
        filename = f"instaagent_{folder or 'all'}_{timestamp}.csv"

        return Response(
            csv_content,
            mimetype='text/csv',
            headers={
                'Content-Disposition': f'attachment; filename="{filename}"',
                'Content-Type': 'text/csv; charset=utf-8',
            },
        )

    @app.route('/export/markdown')
    def export_markdown():
        """
        Export items as Markdown.
        Query param: folder (optional)
        Returns .md file with items organized by folder.
        """
        database = _get_db(app)
        folder = request.args.get('folder', '').strip() or None

        items = database.get_items(
            folder=folder,
            status='active',
            limit=100_000,
            offset=0,
        )

        # Group items by folder for organised output
        by_folder: dict = {}
        for item in items:
            key = item.get('folder', 'custom')
            by_folder.setdefault(key, []).append(item)

        lines = [
            '# InstaAgent Export',
            '',
            f'> Generated on {datetime.utcnow().strftime("%Y-%m-%d %H:%M")} UTC  ',
            f'> Total items: {len(items)}',
            '',
        ]

        folder_meta: dict = {f['name']: f for f in database.get_folders()}

        for folder_name, folder_items in sorted(by_folder.items()):
            meta = folder_meta.get(folder_name, {})
            icon = meta.get('icon') or _FALLBACK_ICONS.get(folder_name, '📁')
            display = meta.get('display_name') or folder_name.replace('_', ' ').title()

            lines.append(f'## {icon} {display}')
            lines.append('')

            for item in folder_items:
                title = item.get('title', 'Untitled')
                source_url = item.get('source_url', '')
                username = item.get('username', '')
                description = item.get('description', '')
                tags = item.get('tags', [])
                created = (item.get('created_at') or '')[:10]

                lines.append(f'### [{title}]({source_url})')
                if username:
                    lines.append(f'**@{username}**  ')
                if description:
                    lines.append(f'{description}  ')
                if tags:
                    tag_str = ' '.join(f'`{t}`' for t in tags)
                    lines.append(f'Tags: {tag_str}  ')
                lines.append(f'*Saved: {created}*')
                lines.append('')

        md_content = '\n'.join(lines)
        timestamp = datetime.utcnow().strftime('%Y%m%d_%H%M%S')
        filename = f"instaagent_{folder or 'all'}_{timestamp}.md"

        return Response(
            md_content,
            mimetype='text/markdown',
            headers={
                'Content-Disposition': f'attachment; filename="{filename}"',
                'Content-Type': 'text/markdown; charset=utf-8',
            },
        )

    # ------------------------------------------------------------------
    # Agents page
    # ------------------------------------------------------------------

    @app.route('/agents')
    def agents_page():
        """Agent management page — list, rename, delete dynamic agents."""
        database = _get_db(app)
        agent_defs = database.get_agent_definitions()
        stats = database.get_stats()
        folders = database.get_folders()
        return render_template(
            'agents.html',
            agent_defs=agent_defs,
            stats=stats,
            folders=folders,
            search_query=None,
            current_folder=None,
        )

    # ------------------------------------------------------------------
    # Agent API endpoints
    # ------------------------------------------------------------------

    @app.route('/api/agents')
    def api_agents():
        """Return all agent definitions."""
        database = _get_db(app)
        return jsonify({'agents': database.get_agent_definitions()})

    @app.route('/api/agents/<int:agent_id>', methods=['PUT', 'DELETE'])
    def api_agent(agent_id):
        """
        PUT  /api/agents/<id>  — rename (body: {"name": "New Name"})
        DELETE /api/agents/<id> — delete (non-builtins only)
        """
        database = _get_db(app)

        if request.method == 'PUT':
            data = request.get_json(silent=True) or {}
            new_name = str(data.get('name') or '').strip()
            if not new_name:
                return jsonify({'success': False, 'error': 'name is required'}), 400
            ok = database.update_agent_definition(agent_id, name=new_name)
            if not ok:
                return jsonify({'success': False, 'error': 'Agent not found or update failed'}), 404
            return jsonify({'success': True})

        elif request.method == 'DELETE':
            ok = database.delete_agent_definition(agent_id)
            if not ok:
                return jsonify({'success': False, 'error': 'Agent not found or is a builtin'}), 400
            return jsonify({'success': True})

    # ------------------------------------------------------------------
    # Error Handlers
    # ------------------------------------------------------------------

    @app.errorhandler(404)
    def not_found(e):
        # Return JSON for API paths, HTML page for browser navigation
        if request.path.startswith('/api/'):
            return jsonify({'error': 'Not found'}), 404
        return render_template('404.html'), 404

    @app.errorhandler(500)
    def server_error(e):
        if request.path.startswith('/api/'):
            return jsonify({'error': 'Server error', 'detail': str(e)}), 500
        return render_template('500.html', detail=str(e)), 500

    return app


def run_dashboard(config: Config, db: Database) -> None:
    """Start the Flask server. Called from the menu bar app in a thread."""
    app = create_app(config, db)
    app.run(
        host=config.web_host,
        port=config.web_port,
        debug=False,
        use_reloader=False,
    )
