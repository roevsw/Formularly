//! End-to-end tests of the `/api/open/*` API, single-instance forwarding,
//! pending opens and the handoff instance state file.

mod common;

use common::{body_text, get, json, post_json, request, TestEnv};
use formularly_server::handoff::read_instance_state;
use formularly_server::instance::{
    check_port, PortStatus, InstanceServer, DEFAULT_TIMEOUT,
};
use formularly_server::{spawn_server, ServerConfig};
use serde_json::{json, Value};
use std::sync::atomic::Ordering;
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

#[test]
fn open_api_health_request_consume_flow() {
    let env = TestEnv::new("open-flow");
    let server = spawn_server(env.builder()).unwrap();
    let port = server.port();

    let health = get(port, "/api/open/health");
    assert_eq!(health.status, 200);
    let data = json(&health);
    assert_eq!(data["ok"], true);
    assert_eq!(data["service"], "eqopen");
    assert_eq!(data["version"], "0.4.1.0");
    assert_eq!(data["pending"], 0);
    assert_eq!(data["openMode"], "panel");
    assert!(data["active"].is_null());

    let minted = post_json(
        port,
        "/api/open/request",
        &json!({
            "equationId": "eq_ABC123DEF456",
            "document": "paper.docx",
            "rev": 3,
            "mode": "window",
            "host": "word",
            "payload": {"ast": {"type": "math", "children": []}, "latex": "x^2"}
        }),
    );
    assert_eq!(minted.status, 200, "{}", body_text(&minted));
    let minted = json(&minted);
    assert_eq!(minted["ok"], true);
    assert_eq!(minted["equationId"], "eq_ABC123DEF456");
    assert_eq!(minted["document"], "paper.docx");
    assert_eq!(minted["rev"], 3);
    assert_eq!(minted["mode"], "window");
    assert_eq!(minted["host"], "word");
    assert_eq!(minted["hasPayload"], true);
    assert_eq!(minted["requestId"].as_str().unwrap().len(), 16);
    assert!(minted["url"].as_str().unwrap().starts_with("formularly://open?token=fq1."));
    assert!(minted["webUrl"].as_str().unwrap().contains("/#open=fq1."));
    assert!(minted["expiresIn"].as_i64().unwrap() >= 0);
    let token = minted["token"].as_str().unwrap().to_string();

    // Resolve does not consume; GET and POST both work.
    let resolved = json(&get(port, &format!("/api/open/resolve?token={token}")));
    assert_eq!(resolved["ok"], true);
    assert_eq!(resolved["consumed"], false);
    assert_eq!(resolved["pending"], true);
    assert_eq!(resolved["equationId"], "eq_ABC123DEF456");
    let resolved_post = json(&post_json(port, "/api/open/resolve", &json!({"token": token})));
    assert_eq!(resolved_post["valid"], true);

    // Consume returns the payload once.
    let consumed = post_json(port, "/api/open/consume", &json!({"token": token}));
    assert_eq!(consumed.status, 200, "{}", body_text(&consumed));
    let consumed = json(&consumed);
    assert_eq!(consumed["ok"], true);
    assert_eq!(consumed["equationId"], "eq_ABC123DEF456");
    assert_eq!(consumed["document"], "paper.docx");
    assert_eq!(consumed["rev"], 3);
    assert_eq!(consumed["payload"]["latex"], "x^2");
    assert_eq!(consumed["wasPending"], true);
    assert!(consumed["openedAt"].as_f64().unwrap() > 0.0);

    // The replay is refused with 410 already_consumed.
    let replay = post_json(port, "/api/open/consume", &json!({"token": token}));
    assert_eq!(replay.status, 410);
    assert_eq!(json(&replay)["code"], "already_consumed");

    // Active equation reflects the consumed token.
    let active = json(&get(port, "/api/open/active"));
    assert_eq!(active["active"]["equationId"], "eq_ABC123DEF456");
    assert_eq!(active["active"]["mode"], "window");
    assert_eq!(active["openMode"], "panel");

    // Mode changes persist in settings.
    assert_eq!(json(&post_json(port, "/api/open/mode", &json!({"mode": "window"})))["openMode"], "window");
    assert_eq!(json(&get(port, "/api/open/mode"))["openMode"], "window");
    let bad_mode = post_json(port, "/api/open/mode", &json!({"mode": "fullscreen"}));
    assert_eq!(bad_mode.status, 400);
    assert_eq!(json(&bad_mode)["code"], "invalid_mode");

    // Active can be set and cleared directly.
    let set = post_json(port, "/api/open/active", &json!({"equationId": "eq_ABC", "rev": "4", "mode": "panel"}));
    assert_eq!(set.status, 200);
    assert_eq!(json(&set)["active"]["rev"], 4);
    assert_eq!(json(&post_json(port, "/api/open/active", &json!({"clear": true})))["active"], Value::Null);
    let bad_active = post_json(port, "/api/open/active", &json!({"equationId": "bad id"}));
    assert_eq!(bad_active.status, 400);
    assert_eq!(json(&bad_active)["code"], "invalid_field");

    // Error cases.
    assert_eq!(get(port, "/api/open/nope").status, 404);
    assert_eq!(get(port, "/api/open/consume").status, 404);
    let missing = post_json(port, "/api/open/request", &json!({}));
    assert_eq!(missing.status, 400);
    assert_eq!(json(&missing)["code"], "missing_equation_id");
    let bad_id = post_json(port, "/api/open/request", &json!({"id": "bad id"}));
    assert_eq!(bad_id.status, 400);
    assert_eq!(json(&bad_id)["code"], "invalid_field");
    let malformed = post_json(port, "/api/open/consume", &json!({"token": "not-a-token"}));
    assert_eq!(malformed.status, 400);
    assert_eq!(json(&malformed)["code"], "malformed");
    let no_token = post_json(port, "/api/open/consume", &json!({}));
    assert_eq!(no_token.status, 400);
    assert_eq!(json(&no_token)["code"], "missing_token");
    let minted2 = json(&post_json(port, "/api/open/request", &json!({"id": "eq_ABC"})));
    let mismatch = post_json(
        port,
        "/api/open/consume",
        &json!({"token": minted2["token"], "equationId": "eq_OTHER0000000"}),
    );
    assert_eq!(mismatch.status, 409);
    assert_eq!(json(&mismatch)["code"], "equation_mismatch");

    // Cancel prevents later use.
    let minted3 = json(&post_json(port, "/api/open/request", &json!({"equationId": "eq_ABC"})));
    let cancel = post_json(port, "/api/open/cancel", &json!({"token": minted3["token"]}));
    assert_eq!(cancel.status, 200);
    assert_eq!(json(&cancel)["cancelled"], true);
    assert_eq!(
        post_json(port, "/api/open/consume", &json!({"token": minted3["token"]})).status,
        410
    );
    server.shutdown();
    env.cleanup();
}

#[test]
fn open_api_cors_and_host_checks_over_http() {
    let env = TestEnv::new("open-cors");
    let server = spawn_server(env.builder()).unwrap();
    let port = server.port();
    let origin = "http://localhost:3000";

    let allowed = post_json_with_origin(port, "/api/open/request", &json!({"equationId": "eq_ABC"}), origin);
    assert_eq!(allowed.status, 200);
    assert_eq!(allowed.headers.get("access-control-allow-origin"), Some(origin));
    assert_eq!(allowed.headers.get("vary"), Some("Origin"));

    let preflight = request(
        port,
        "OPTIONS",
        "/api/open/request",
        &[
            ("Host", &format!("127.0.0.1:{port}")),
            ("Origin", "https://localhost:8443"),
            ("Access-Control-Request-Method", "POST"),
        ],
        None,
    );
    assert_eq!(preflight.status, 204);
    assert_eq!(preflight.headers.get("access-control-allow-origin"), Some("https://localhost:8443"));
    assert!(preflight.headers.get("access-control-allow-methods").unwrap().contains("POST"));

    let evil = post_json_with_origin(port, "/api/open/request", &json!({"equationId": "eq_ABC"}), "https://evil.example");
    assert_eq!(evil.status, 403);
    assert_eq!(json(&evil)["code"], "forbidden");
    assert!(evil.headers.get("access-control-allow-origin").is_none());

    let evil_preflight = request(
        port,
        "OPTIONS",
        "/api/open/request",
        &[("Host", &format!("127.0.0.1:{port}")), ("Origin", "https://evil.example")],
        None,
    );
    assert_eq!(evil_preflight.status, 403);

    // Missing Origin is fine for command-line clients; a foreign Host is not.
    assert_eq!(post_json(port, "/api/open/request", &json!({"equationId": "eq_ABC"})).status, 200);
    let bad_host = request(port, "GET", "/api/open/health", &[("Host", "evil.example")], None);
    assert_eq!(bad_host.status, 403);
    assert_eq!(json(&bad_host)["code"], "forbidden");
    assert_eq!(
        request(port, "GET", "/api/open/health", &[("Host", &format!("localhost:{port}"))], None).status,
        200
    );
    server.shutdown();
    env.cleanup();
}

fn post_json_with_origin(port: u16, target: &str, body: &Value, origin: &str) -> formularly_server::http::ClientResponse {
    let raw = serde_json::to_vec(body).unwrap();
    request(
        port,
        "POST",
        target,
        &[
            ("Host", &format!("127.0.0.1:{port}")),
            ("Origin", origin),
            ("Content-Type", "application/json"),
        ],
        Some(&raw),
    )
}

#[test]
fn launch_without_instance_leaves_pending_requests() {
    let env = TestEnv::new("open-pending");
    let server = spawn_server(env.builder()).unwrap();
    let port = server.port();

    let launched = post_json(port, "/api/open/launch", &json!({"equationId": "eq_PENDING1"}));
    assert_eq!(launched.status, 200, "{}", body_text(&launched));
    let data = json(&launched);
    assert_eq!(data["ok"], true);
    assert_eq!(data["launched"], false);
    assert_eq!(data["via"], "pending");
    assert_eq!(data["equationId"], "eq_PENDING1");
    assert!(data["token"].as_str().unwrap().starts_with("fq1."));

    let pending = json(&get(port, "/api/open/pending"));
    assert_eq!(pending["pending"].as_array().unwrap().len(), 1);
    assert_eq!(pending["pending"][0]["equationId"], "eq_PENDING1");

    let taken = json(&post_json(port, "/api/open/pending/take", &json!({})));
    assert_eq!(taken["taken"].as_array().unwrap().len(), 1);
    assert_eq!(json(&get(port, "/api/open/pending"))["pending"].as_array().unwrap().len(), 0);

    post_json(port, "/api/open/launch", &json!({"equationId": "eq_PENDING2"}));
    post_json(port, "/api/open/launch", &json!({"equationId": "eq_PENDING3"}));
    let cleared = json(&post_json(port, "/api/open/pending/clear", &json!({})));
    assert_eq!(cleared["cleared"], 2);
    assert_eq!(json(&get(port, "/api/open/pending"))["pending"].as_array().unwrap().len(), 0);
    server.shutdown();
    env.cleanup();
}

#[test]
fn launch_forwards_to_a_running_instance() {
    let env = TestEnv::new("open-instance");
    let ident = format!("test{}", formularly_server::util::random_hex_id(4));
    let address = formularly_server::instance::endpoint_address(&ident);
    let family = formularly_server::instance::endpoint_family();
    let instance_file = env.runtime_dir.join("instance-ipc.json");
    let lock_file = env.runtime_dir.join("instance-ipc.lock");
    let seen: Arc<Mutex<Vec<Value>>> = Arc::new(Mutex::new(Vec::new()));
    let seen_clone = Arc::clone(&seen);
    let handler: formularly_server::instance::InstanceHandler = Box::new(move |request: &Value| {
        seen_clone.lock().unwrap().push(request.clone());
        json!({"ok": true, "focused": true, "service": "formularly-open"})
    });
    let instance = InstanceServer::with_paths(
        handler,
        &address,
        family,
        instance_file.clone(),
        lock_file.clone(),
    );
    instance.start().unwrap();

    let mut config = ServerConfig::new(&env.root);
    // Port 0 lets the system pick a free port; the default would collide with
    // a service already listening on 8000.
    config.port = 0;
    config.instance_file = Some(instance_file.clone());
    config.lock_file = Some(lock_file.clone());
    let server = spawn_server(env.builder().config(config)).unwrap();
    let port = server.port();

    let launched = post_json(
        port,
        "/api/open/launch",
        &json!({"equationId": "eq_INSTANCE1", "document": "deck.pptx", "mode": "window"}),
    );
    assert_eq!(launched.status, 200, "{}", body_text(&launched));
    let data = json(&launched);
    assert_eq!(data["ok"], true);
    assert_eq!(data["launched"], false);
    assert_eq!(data["via"], "instance");
    assert_eq!(data["focused"], true);
    assert_eq!(data["equationId"], "eq_INSTANCE1");
    assert_eq!(data["document"], "deck.pptx");
    let token = data["token"].as_str().unwrap().to_string();

    // The running instance received the open action with the minted token.
    let requests = seen.lock().unwrap().clone();
    assert_eq!(requests.len(), 1);
    assert_eq!(requests[0]["action"], "open");
    assert_eq!(requests[0]["token"], token);
    // The request is no longer pending because it was delivered.
    assert_eq!(json(&get(port, "/api/open/pending"))["pending"].as_array().unwrap().len(), 0);
    // The token is a real single-use token for this server.
    let consumed = post_json(port, "/api/open/consume", &json!({"token": token}));
    assert_eq!(consumed.status, 200);
    assert_eq!(json(&consumed)["equationId"], "eq_INSTANCE1");
    assert_eq!(post_json(port, "/api/open/consume", &json!({"token": token})).status, 410);

    assert!(instance.requests_handled() >= 1);
    instance.stop();
    server.shutdown();
    env.cleanup();
}

#[test]
fn instance_state_file_and_port_probe() {
    let env = TestEnv::new("open-state");
    let server = spawn_server(env.builder()).unwrap();
    let port = server.port();

    // Publishing writes instance.json into the runtime directory with the
    // handoff token pages use.
    let state = server
        .state
        .publish_instance_state("127.0.0.1", port, "http")
        .unwrap();
    assert_eq!(state.version, "0.4.1.0");
    assert_eq!(state.port, port);
    assert_eq!(state.scheme, "http");
    assert_eq!(state.token, server.state.handoff.token);
    assert_eq!(state.instance_id, server.state.handoff.instance_id);
    let on_disk = read_instance_state(Some(&env.runtime_dir)).unwrap().unwrap();
    // The server process and the publish call can race on the start time; every
    // other field and the start time within a few seconds must agree.
    assert_eq!(on_disk.instance_id, state.instance_id);
    assert_eq!(on_disk.pid, state.pid);
    assert_eq!(on_disk.host, state.host);
    assert_eq!(on_disk.port, state.port);
    assert_eq!(on_disk.scheme, state.scheme);
    assert_eq!(on_disk.token, state.token);
    assert_eq!(on_disk.version, state.version);
    assert!((on_disk.started_at - state.started_at).abs() < 5.0);
    assert_eq!(on_disk.base_url(), format!("http://127.0.0.1:{port}"));
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let mode = std::fs::metadata(env.runtime_dir.join("instance.json"))
            .unwrap()
            .permissions()
            .mode()
            & 0o777;
        assert_eq!(mode, 0o600);
    }
    // The handoff API answers on the same port.
    assert_eq!(json(&get(port, "/api/handoff/ping"))["instance_id"], state.instance_id);
    server.state.remove_instance_state();
    assert!(read_instance_state(Some(&env.runtime_dir)).unwrap().is_none());

    // Binding a port that is already taken fails immediately.
    let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    let busy_port = listener.local_addr().unwrap().port();
    let started = Instant::now();
    let probe = check_port("127.0.0.1", busy_port, Duration::from_millis(200));
    assert_eq!(probe.status, PortStatus::InUse);
    assert!(started.elapsed() < Duration::from_millis(500), "probe took {:?}", started.elapsed());
    let mut config = ServerConfig::new(&env.root);
    config.port = busy_port;
    let started = Instant::now();
    let result = spawn_server(env.builder().config(config));
    assert!(result.is_err());
    assert!(started.elapsed() < Duration::from_secs(1));
    drop(listener);
    server.shutdown();
    env.cleanup();
}

#[test]
fn instance_requests_are_served_by_the_broker_handler() {
    // The broker's instance handler answers ping/state/set_mode/open without
    // going through HTTP.
    let env = TestEnv::new("open-broker");
    let base = env.base.join("isolated");
    std::fs::create_dir_all(&base).unwrap();
    let broker = formularly_server::OpenBroker::isolated(base.join("config"), base.join("runtime"));
    let ping = broker.handle_instance_request(&json!({"action": "ping"}));
    assert_eq!(ping["ok"], true);
    assert_eq!(ping["service"], "formularly-open");
    assert_eq!(ping["mode"], "panel");

    let mode = broker.handle_instance_request(&json!({"action": "set_mode", "mode": "window"}));
    assert_eq!(mode["openMode"], "window");
    assert_eq!(broker.get_mode().unwrap()["openMode"], "window");

    let opened = broker.handle_instance_request(&json!({
        "action": "open",
        "payload": {"equationId": "eq_INSTANCE", "document": "d.docx", "mode": "panel"}
    }));
    assert_eq!(opened["ok"], true, "{opened}");
    assert_eq!(opened["equationId"], "eq_INSTANCE");
    assert_eq!(opened["focused"], true);

    let bad = broker.handle_instance_request(&json!({"action": "nope"}));
    assert_eq!(bad["ok"], false);
    assert_eq!(bad["code"], "unknown_action");
    let state = broker.handle_instance_request(&json!({"action": "state"}));
    assert_eq!(state["active"]["equationId"], "eq_INSTANCE");
    let _ = std::fs::remove_dir_all(&env.base);
}

#[test]
fn timeout_constant_is_reasonable() {
    assert!(DEFAULT_TIMEOUT >= Duration::from_secs(1));
    let _ = Ordering::SeqCst;
}

#[test]
fn pending_token_and_replay_guard_survive_a_restart() {
    let env = TestEnv::new("open-restart");
    let token;
    {
        let server = spawn_server(env.builder()).unwrap();
        let launched = json(&post_json(server.port(), "/api/open/launch", &json!({
            "equationId": "eq_RESTART",
            "document": "paper.docx",
            "mode": "panel",
            "payload": {"latex": "e^{i\\pi}+1=0"}
        })));
        token = launched["token"].as_str().unwrap().to_string();
        assert_eq!(json(&get(server.port(), "/api/open/pending"))["pending"].as_array().unwrap().len(), 1);
        server.shutdown();
    }
    // A fresh server over the same configuration and runtime directories
    // picks up the pending request from disk.
    let server = spawn_server(env.builder()).unwrap();
    let port = server.port();
    assert_eq!(json(&get(port, "/api/open/pending"))["pending"].as_array().unwrap().len(), 1);
    let consumed = post_json(port, "/api/open/consume", &json!({"token": token}));
    assert_eq!(consumed.status, 200, "{}", body_text(&consumed));
    let data = json(&consumed);
    assert_eq!(data["equationId"], "eq_RESTART");
    assert_eq!(data["document"], "paper.docx");
    assert_eq!(data["payload"]["latex"], "e^{i\\pi}+1=0");
    assert_eq!(data["wasPending"], true);
    // The replay guard is file-backed, so a second process still refuses it.
    assert_eq!(json(&get(port, "/api/open/pending"))["pending"].as_array().unwrap().len(), 0);
    let replay = post_json(port, "/api/open/consume", &json!({"token": token}));
    assert_eq!(replay.status, 410);
    assert_eq!(json(&replay)["code"], "already_consumed");
    server.shutdown();
    // And a third start still remembers the consumed nonce.
    let server = spawn_server(env.builder()).unwrap();
    let replay = post_json(server.port(), "/api/open/consume", &json!({"token": token}));
    assert_eq!(replay.status, 410);
    server.shutdown();
    env.cleanup();
}
