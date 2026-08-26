// REPLICA Qt event-filter adapter.
#pragma once
#include <QObject>
#include <QFile>
#include <QElapsedTimer>

class QMouseEvent;
class QKeyEvent;
class QWheelEvent;
class QNetworkReply;

class TelemetryFilter : public QObject
{
    Q_OBJECT
public:
    static TelemetryFilter *instance();
    void install();
    void markRendererReady();
    void emitNetworkMutation(QNetworkReply *reply, const QByteArray &operation, const QByteArray &path);
    Q_INVOKABLE void emitAssistiveActivation(const QString &control);

protected:
    bool eventFilter(QObject *obj, QEvent *event) override;

private:
    explicit TelemetryFilter(QObject *parent = nullptr);
    void writeLine(const QByteArray &json);
    double nowMs() const;
    QByteArray jsonString(const QString &value) const;
    QByteArray targetFields(QObject *obj) const;
    QByteArray inferActionId(QObject *obj, const char *fallback) const;
    QByteArray inferCategory(const QByteArray &actionId) const;
    void emitContext(const char *name, const QByteArray &detail);
    void emitAction(const QByteArray &actionId, const QByteArray &category = QByteArray(),
                    const QByteArray &source = QByteArray("qt-control"), const QByteArray &target = QByteArray());
    void onMouse(QObject *obj, QMouseEvent *e, const char *kind);
    void onKey(QObject *obj, QKeyEvent *e, const char *kind);
    void onWheel(QObject *obj, QWheelEvent *e);
    void onFocus(QObject *obj);

    QFile m_pipe;
    QElapsedTimer m_timer;
    bool m_inited = false;
    double m_lastMoveMs = 0;
    static constexpr double MOVE_MIN_MS = 25.0;
};
