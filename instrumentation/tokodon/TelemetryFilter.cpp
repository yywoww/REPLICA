// REPLICA Qt event-filter adapter.
#include "TelemetryFilter.h"
#include <QCoreApplication>
#include <QMouseEvent>
#include <QKeyEvent>
#include <QWheelEvent>
#include <QFocusEvent>
#include <QMetaEnum>
#include <QBuffer>
#include <QNetworkReply>
#include <QNetworkRequest>
#include <QQuickItem>
#include <QWindow>
#include <cstring>

TelemetryFilter *TelemetryFilter::instance()
{
    static TelemetryFilter inst;
    return &inst;
}

TelemetryFilter::TelemetryFilter(QObject *parent) : QObject(parent)
{
    m_timer.start();
}

double TelemetryFilter::nowMs() const
{
    return static_cast<double>(m_timer.elapsed()) / 1.0; // ms
}

void TelemetryFilter::writeLine(const QByteArray &json)
{
    if (!m_pipe.isOpen()) return;
    m_pipe.write(json);
    m_pipe.write("\n");
    m_pipe.flush();
}

QByteArray TelemetryFilter::jsonString(const QString &value) const
{
    QByteArray out = value.toUtf8();
    out.replace("\\", "\\\\");
    out.replace("\"", "\\\"");
    out.replace("\n", " ");
    out.replace("\r", " ");
    return "\"" + out.left(120) + "\"";
}

QByteArray TelemetryFilter::targetFields(QObject *obj) const
{
    if (!obj) return QByteArray();
    const QString className = QString::fromLatin1(obj->metaObject()->className());
    QString controlKind = "other";
    const QString lower = className.toLower();
    if (lower.contains("button")) controlKind = "button";
    else if (lower.contains("input") || lower.contains("edit")) controlKind = "input";
    else if (lower.contains("list") || lower.contains("delegate")) controlKind = "container";
    QByteArray out = ",\"target\":{\"controlKind\":" + jsonString(controlKind) + "}";
    if (auto *item = qobject_cast<QQuickItem *>(obj)) {
        const QPointF topLeft = item->mapToScene(QPointF(0, 0));
        if (item->width() > 0 && item->height() > 0) {
            out += ",\"targetBounds\":{\"left\":" + QByteArray::number(topLeft.x(), 'f', 1)
                + ",\"top\":" + QByteArray::number(topLeft.y(), 'f', 1)
                + ",\"width\":" + QByteArray::number(item->width(), 'f', 1)
                + ",\"height\":" + QByteArray::number(item->height(), 'f', 1) + "}";
        }
        if (item->window()) {
            out += ",\"windowBounds\":{\"left\":0,\"top\":0,\"width\":"
                + QByteArray::number(item->window()->width())
                + ",\"height\":" + QByteArray::number(item->window()->height()) + "}";
            out += ",\"deviceScaleFactor\":" + QByteArray::number(item->window()->devicePixelRatio(), 'f', 2);
        }
    }
    return out;
}

QByteArray TelemetryFilter::inferActionId(QObject *obj, const char *fallback) const
{
    const QString raw = QString::fromLatin1(fallback) + " "
        + (obj ? QString::fromLatin1(obj->metaObject()->className()) : QString()) + " "
        + (obj ? obj->objectName() : QString());
    const QString value = raw.toLower();
    if (value.contains("search")) return "search.open";
    if (value.contains("timeline") || value.contains("home")) return "timeline.open";
    if (value.contains("notification")) return "notifications.open";
    if (value.contains("profile") || value.contains("account")) return "profile.open";
    if (value.contains("post_interaction") || value.contains("favorite") || value.contains("favourite")) return "status.interact";
    if (value.contains("reply")) return "status.reply";
    if (value.contains("boost") || value.contains("reblog")) return "status.boost";
    return QByteArray();
}

QByteArray TelemetryFilter::inferCategory(const QByteArray &actionId) const
{
    if (actionId.startsWith("status.")) return "social";
    if (actionId.startsWith("timeline") || actionId.startsWith("navigation") || actionId.startsWith("notifications") || actionId.startsWith("profile")) return "navigation";
    if (actionId.startsWith("search")) return "search";
    if (actionId.startsWith("settings")) return "settings";
    return "application_operation";
}

void TelemetryFilter::emitContext(const char *name, const QByteArray &detail)
{
    QByteArray line = "{\"layer\":\"metadata\",\"name\":\"";
    line += name;
    line += "\",\"clock\":\"qt-main\",\"at\":0,\"detail\":";
    line += detail;
    line += "}";
    writeLine(line);
}

void TelemetryFilter::install()
{
    if (m_inited) return;
    m_inited = true;

    QByteArray pipePath = qgetenv("AGENT_TELEMETRY_PIPE");
    if (pipePath.isEmpty()) pipePath = "agent_telemetry.pipe";
    m_pipe.setFileName(QString::fromUtf8(pipePath));
    m_pipe.open(QIODevice::WriteOnly | QIODevice::Append | QIODevice::Unbuffered);

    emitContext("session_start", "{\"application\":\"Tokodon\",\"framework\":\"Qt6/Kirigami\",\"profile\":\"tokodon-qt-v1\"}");
    emitContext("renderer_load_started", "{\"surface\":\"kirigami\"}");

    qApp->installEventFilter(this);
}

void TelemetryFilter::markRendererReady()
{
    emitContext("renderer_ready", "{\"surface\":\"kirigami\"}");
}

void TelemetryFilter::emitAction(const QByteArray &actionId, const QByteArray &category, const QByteArray &source, const QByteArray &target)
{
    const QByteArray finalCategory = category.isEmpty() ? inferCategory(actionId) : category;
    QByteArray line = "{\"layer\":\"action\",\"name\":\"invoked\",\"clock\":\"qt-main\",\"at\":";
    line += QByteArray::number(nowMs(), 'f', 1);
    line += ",\"detail\":{\"actionId\":\"" + actionId
        + "\",\"category\":\"" + finalCategory
        + "\",\"actionSource\":\"" + source + "\"";
    if (!target.isEmpty()) line += target;
    line += "}}";
    writeLine(line);
}

void TelemetryFilter::emitNetworkMutation(QNetworkReply *reply, const QByteArray &operation, const QByteArray &path)
{
    if (!reply || operation == "GET") return;
    QByteArray actionId = "social.mutate";
    if (path.contains("/favourite")) actionId = "status.favorite";
    else if (path.contains("/unfavourite")) actionId = "status.unfavorite";
    else if (path.contains("/reblog")) actionId = "status.boost";
    else if (path.contains("/unreblog")) actionId = "status.unboost";
    else if (path.contains("/bookmark")) actionId = "status.bookmark";
    else if (path.contains("/unbookmark")) actionId = "status.unbookmark";
    else if (path.contains("/follow")) actionId = "account.follow";
    else if (path.contains("/statuses")) actionId = operation == "DELETE" ? "status.delete" : "status.publish";
    emitAction(actionId, "social", "network-intent");
}

void TelemetryFilter::emitAssistiveActivation(const QString &control)
{
    const QByteArray controlId = control.toUtf8();
    QByteArray actionId = inferActionId(nullptr, controlId.constData());
    if (controlId == "sidebar_navigation") actionId = "timeline.open";
    else if (controlId == "post_interaction") actionId = "status.interact";

    QByteArray line = "{\"layer\":\"input\",\"kind\":\"assistive_activate\","
                      "\"inputSource\":\"qt-accessibility-activation\",\"clock\":\"qt-main\",\"at\":";
    line += QByteArray::number(nowMs(), 'f', 1);
    line += ",\"detail\":{\"controlKind\":" + jsonString(control) + "}}";
    writeLine(line);
    if (!actionId.isEmpty()) emitAction(actionId, QByteArray(), "qt-accessibility", QByteArray());
}

void TelemetryFilter::onMouse(QObject *obj, QMouseEvent *e, const char *kind)
{
    if (strcmp(kind, "pointermove") == 0) {
        double t = nowMs();
        if (t - m_lastMoveMs < MOVE_MIN_MS) return;
        m_lastMoveMs = t;
    }

    int btn = static_cast<int>(e->button());
    int buttons = static_cast<int>(e->buttons());
    QPointF pos = e->scenePosition();

    QByteArray line;
    line = "{\"layer\":\"input\",\"kind\":\"";
    line += kind;
    line += "\",\"inputSource\":\"qt-eventfilter\",\"clock\":\"qt-main\",\"at\":";
    line += QByteArray::number(nowMs(), 'f', 1);
    line += ",\"pointer\":{\"x\":";
    line += QByteArray::number(pos.x(), 'f', 0);
    line += ",\"y\":";
    line += QByteArray::number(pos.y(), 'f', 0);
    line += ",\"button\":";
    line += QByteArray::number(btn);
    line += ",\"buttons\":";
    line += QByteArray::number(buttons);
    line += ",\"pointerType\":\"mouse\"}";
    line += targetFields(obj);
    line += "}";
    writeLine(line);
    if (strcmp(kind, "pointerup") == 0) {
        const QByteArray actionId = inferActionId(obj, "pointerup");
        if (!actionId.isEmpty()) emitAction(actionId, QByteArray(), "qt-pointer-release", targetFields(obj));
    }
}

void TelemetryFilter::onKey(QObject *obj, QKeyEvent *e, const char *kind)
{
    int key = e->key();
    bool repeat = e->isAutoRepeat();
    QString text = e->text();
    int mods = e->modifiers();

    QByteArray line;
    line = "{\"layer\":\"input\",\"kind\":\"";
    line += kind;
    line += "\",\"inputSource\":\"qt-eventfilter\",\"clock\":\"qt-main\",\"at\":";
    line += QByteArray::number(nowMs(), 'f', 1);
    const char *keyClass = (key == Qt::Key_Return || key == Qt::Key_Enter) ? "enter"
        : (key == Qt::Key_Backspace || key == Qt::Key_Delete) ? "deletion"
        : (text.length() == 1) ? "character" : "other";
    line += ",\"key\":{\"keyClass\":\"";
    line += keyClass;
    line += "\",\"repeat\":";
    line += repeat ? "true" : "false";
    line += ",\"textLength\":";
    line += QByteArray::number(text.length());
    line += "},\"modifiers\":{\"alt\":";
    line += (mods & Qt::AltModifier) ? "true" : "false";
    line += ",\"ctrl\":";
    line += (mods & Qt::ControlModifier) ? "true" : "false";
    line += ",\"meta\":";
    line += (mods & Qt::MetaModifier) ? "true" : "false";
    line += ",\"shift\":";
    line += (mods & Qt::ShiftModifier) ? "true" : "false";
    line += "}";
    line += targetFields(obj);
    line += "}";
    writeLine(line);
    if (strcmp(kind, "keydown") == 0 && (key == Qt::Key_Return || key == Qt::Key_Enter)) {
        emitAction("search.submit", "search", "qt-keyboard-enter", targetFields(obj));
    }
}

void TelemetryFilter::onWheel(QObject *obj, QWheelEvent *e)
{
    QPointF delta = e->angleDelta();

    QByteArray line;
    line = "{\"layer\":\"input\",\"kind\":\"wheel\",\"inputSource\":\"qt-eventfilter\","
           "\"clock\":\"qt-main\",\"at\":";
    line += QByteArray::number(nowMs(), 'f', 1);
    line += ",\"wheel\":{\"deltaY\":";
    line += QByteArray::number(delta.y(), 'f', 0);
    line += ",\"deltaX\":";
    line += QByteArray::number(delta.x(), 'f', 0);
    line += ",\"deltaMode\":\"line\"}";
    line += targetFields(obj);
    line += "}";
    writeLine(line);
}

void TelemetryFilter::onFocus(QObject *obj)
{
    QByteArray line;
    line = "{\"layer\":\"input\",\"kind\":\"focus\",\"inputSource\":\"qt-eventfilter\","
           "\"clock\":\"qt-main\",\"at\":";
    line += QByteArray::number(nowMs(), 'f', 1);
    line += targetFields(obj);
    line += "}";
    writeLine(line);
}

bool TelemetryFilter::eventFilter(QObject *obj, QEvent *event)
{
    switch (event->type()) {
    case QEvent::MouseButtonPress:
        onMouse(obj, static_cast<QMouseEvent*>(event), "pointerdown");
        break;
    case QEvent::MouseButtonRelease:
        onMouse(obj, static_cast<QMouseEvent*>(event), "pointerup");
        break;
    case QEvent::MouseMove:
        onMouse(obj, static_cast<QMouseEvent*>(event), "pointermove");
        break;
    case QEvent::MouseButtonDblClick:
        onMouse(obj, static_cast<QMouseEvent*>(event), "pointerdown");
        break;
    case QEvent::KeyPress:
        onKey(obj, static_cast<QKeyEvent*>(event), "keydown");
        break;
    case QEvent::KeyRelease:
        onKey(obj, static_cast<QKeyEvent*>(event), "keyup");
        break;
    case QEvent::Wheel:
        onWheel(obj, static_cast<QWheelEvent*>(event));
        break;
    case QEvent::FocusIn:
        onFocus(obj);
        break;
    default:
        break;
    }
    return false;
}
