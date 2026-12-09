"""Route a handler event to the class named in handlers_config.json.

The event is {"handler": "<name>", "payload": {...}}. Each handler implements
run(payload). The hub reaches this module through the peer compute module for
the active cloud. This file does not call a cloud API.
"""


import json
import importlib
import traceback
import os
from pathlib import Path
from typing import Dict, Any, Optional
from datetime import datetime, date

# Cache for handler instances
_handler_cache: Dict[str, Any] = {}

# Cache for handler modules configuration
_handler_modules_cache: Optional[Dict[str, str]] = None


def normalize_for_json(obj):
    """
    Recursively normalize objects for JSON serialization.
    Handles datetime, date, and other non-serializable types.
    """
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    elif isinstance(obj, dict):
        return {k: normalize_for_json(v) for k, v in obj.items()}
    elif isinstance(obj, (list, tuple)):
        return [normalize_for_json(item) for item in obj]
    elif hasattr(obj, '__dict__'):
        return normalize_for_json(obj.__dict__)
    return obj


class UniversalEncoder(json.JSONEncoder):
    """JSON encoder that handles datetime and other non-serializable types."""
    def default(self, obj):
        if isinstance(obj, (datetime, date)):
            return obj.isoformat()
        return super(UniversalEncoder, self).default(obj)


def _stamp_invocation_jwt(target: Any, claims: Any) -> None:
    if target is None:
        return
    if hasattr(target, "set_invocation_jwt_claims"):
        target.set_invocation_jwt_claims(claims)
        return
    auc = getattr(target, "AUC", None)
    if auc is not None and hasattr(auc, "set_invocation_jwt_claims"):
        auc.set_invocation_jwt_claims(claims)


def _apply_invocation_context(handler: Any, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Install forwarded JWT on handler controllers (no Flask in Docker/Lambda)."""
    claims = payload.get("_jwt_claims") if isinstance(payload, dict) else None
    try:
        from renglo.runtime import apply_handler_invocation_context

        payload = apply_handler_invocation_context(handler, payload)
    except ImportError:
        if isinstance(payload, dict):
            payload.pop("_jwt_claims", None)
    # Image renglo may not stamp DAC yet; always pin nested writers.
    for attr in ("AUC", "CHC", "SHC", "DAC", "BPC", "DCC", "GRC"):
        _stamp_invocation_jwt(getattr(handler, attr, None), claims)
    return payload if isinstance(payload, dict) else {}


def load_handler_config() -> Dict[str, str]:
    """
    Load handler configuration from JSON file.
    
    The config file is expected to be at the same level as handlers_router.py
    (in the package root directory).
    
    Returns:
        Dictionary mapping handler names to module paths
        
    Raises:
        FileNotFoundError: If config file doesn't exist
        json.JSONDecodeError: If config file is invalid JSON
        KeyError: If config file doesn't have 'handlers' key
    """
    global _handler_modules_cache
    
    # Return cached config if already loaded
    if _handler_modules_cache is not None:
        return _handler_modules_cache
    
    # Try multiple paths to find the config file
    # Priority order:
    # 1. Same directory as this file (works in Lambda: /var/task/handlers_config.json)
    #    and local development (package root)
    # 2. Current working directory (fallback for Lambda if __file__ path differs)
    # 3. Parent directory (fallback for package installations)
    config_paths = [
        Path(__file__).parent / 'handlers_config.json',  # Primary: same dir as handlers_router.py
    ]
    
    # Add current working directory check (Lambda working dir is typically /var/task/)
    cwd_config = Path('handlers_config.json')
    if cwd_config.exists() and cwd_config not in config_paths:
        config_paths.append(cwd_config)
    
    # Add parent directory as fallback
    parent_config = Path(__file__).parent.parent / 'handlers_config.json'
    if parent_config not in config_paths:
        config_paths.append(parent_config)
    
    config_data = None
    for config_path in config_paths:
        if config_path.exists():
            try:
                with open(config_path, 'r') as f:
                    config_data = json.load(f)
                break
            except (json.JSONDecodeError, IOError) as e:
                # Try next path
                continue
    
    if config_data is None:
        raise FileNotFoundError(
            f"Handler configuration file 'handlers_config.json' not found. "
            f"Tried: {[str(p) for p in config_paths]}"
        )
    
    if 'handlers' not in config_data:
        raise KeyError(
            "Handler configuration file must contain a 'handlers' key with handler mappings"
        )
    
    _handler_modules_cache = config_data['handlers']
    return _handler_modules_cache


def get_handler_modules() -> Dict[str, str]:
    """
    Get handler modules configuration, loading from file if needed.
    
    Returns:
        Dictionary mapping handler names to module paths
    """
    try:
        return load_handler_config()
    except (FileNotFoundError, json.JSONDecodeError, KeyError) as e:
        # Fallback to empty dict with error message
        print(f"Warning: Failed to load handler config: {e}")
        return {}


def _handler_class_name(handler_name: str) -> str:
    return "".join(part.capitalize() for part in handler_name.split("_") if part)


def _load_named_handler(module_name: str, class_name: str):
    module = importlib.import_module(module_name)
    return getattr(module, class_name)()


def get_handler(handler_name: str, extension: str = ""):
    """
    Get a handler instance by name, using caching for performance.

    A shared peer hosts more than one extension, and those extensions can
    register the same handler name. When the call names an extension, load
    ``<extension>.handlers.<handler>`` before the shared name map.

    Args:
        handler_name: Name of the handler
        extension: Extension package the caller asked for

    Returns:
        Handler instance

    Raises:
        ValueError: If handler_name is not found or cannot be imported
    """
    extension = str(extension or "").strip()
    cache_key = f"{extension}/{handler_name}" if extension else handler_name
    if cache_key in _handler_cache:
        return _handler_cache[cache_key]

    if extension and "/" not in handler_name:
        module_name = f"{extension}.handlers.{handler_name}"
        try:
            handler_instance = _load_named_handler(
                module_name, _handler_class_name(handler_name)
            )
        except (ModuleNotFoundError, AttributeError):
            handler_instance = None
        if handler_instance is not None:
            _handler_cache[cache_key] = handler_instance
            return handler_instance

    handler_modules = get_handler_modules()

    if handler_name not in handler_modules:
        available = ', '.join(sorted(handler_modules.keys())) if handler_modules else 'none'
        raise ValueError(
            f"Handler '{handler_name}' not found. "
            f"Available handlers: {available}"
        )

    module_path = handler_modules[handler_name]
    module_name, class_name = module_path.rsplit('.', 1)

    try:
        handler_instance = _load_named_handler(module_name, class_name)
        _handler_cache[cache_key] = handler_instance
        return handler_instance
    except Exception as e:
        raise ValueError(
            f"Failed to import handler '{handler_name}': {str(e)}"
        ) from e


def handle(event: Dict[str, Any], context: Any) -> Dict[str, Any]:
    """
    AWS Lambda handler entry point.
    
    Expected event format:
    {
        "handler": "handler_name",
        "payload": {...}  # Payload to pass to handler.run()
    }
    
    Args:
        event: Lambda event dictionary
        context: Lambda context object
        
    Returns:
        Dictionary with 'statusCode', 'success', and 'body'/'error' fields
    """
    try:
        # Parse event
        if isinstance(event, str):
            event = json.loads(event)
        
        # Extract handler name and payload
        handler_name = event.get('handler')
        if not handler_name:
            return {
                'statusCode': 400,
                'success': False,
                'error': 'Missing required field: handler'
            }
        
        payload = event.get('payload', {})
        
        # Ensure payload is a dict
        if payload is None:
            payload = {}
        if not isinstance(payload, dict):
            payload = {}
        
        # Extract subhandler from handler name if present (e.g., "helper_snapshot/ls")
        # This matches the behavior in schd_loader.py for backwards compatibility
        subhandler = None
        base_handler_name = handler_name
        
        if '/' in handler_name:
            # Split handler name by '/' to extract subhandler
            parts = handler_name.split('/', 1)
            base_handler_name = parts[0]
            subhandler = parts[1] if len(parts) > 1 else None
            
            if subhandler:
                print(f'Subhandler detected: {subhandler}')
                # Inject subhandler into payload if not already present (allow override)
                if 'subhandler' not in payload:
                    payload['subhandler'] = subhandler
                    print(f'Injected subhandler into payload: {subhandler}')
        
        # Get and run handler using base handler name
        print(f'[handlers_router] Getting handler: {base_handler_name}')
        handler = get_handler(base_handler_name, str(payload.get("tool") or ""))
        payload = _apply_invocation_context(handler, payload)
        print(f'[handlers_router] Running handler with payload: {json.dumps(payload, default=str)}')
        result = handler.run(payload)
        print(f'[handlers_router] Handler completed. Result type: {type(result)}')
        
        # Normalize result for JSON serialization (handles datetime objects)
        normalized_result = normalize_for_json(result)
        
        return {
            'statusCode': 200,
            'success': True,
            'body': normalized_result
        }
        
    except ValueError as e:
        return {
            'statusCode': 400,
            'success': False,
            'error': str(e)
        }
    except Exception as e:
        error_msg = str(e)
        error_trace = traceback.format_exc()
        print(f"[handlers_router] ERROR: {error_msg}")
        print(f"[handlers_router] Traceback: {error_trace}")
        
        # Normalize error response for JSON serialization
        error_result = {
            'error': error_msg,
            'traceback': error_trace
        }
        normalized_error = normalize_for_json(error_result)
        
        return {
            'statusCode': 500,
            'success': False,
            **normalized_error
        }


# For local testing
if __name__ == '__main__':
    test_event = {
        'handler': 's3_browser',
        'payload': {
            'bucket': 'test-bucket',
            'prefix': 'test/'
        }
    }
    result = handle(test_event, None)
    print(json.dumps(result, indent=2))
