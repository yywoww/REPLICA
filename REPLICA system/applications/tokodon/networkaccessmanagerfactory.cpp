// SPDX-FileCopyrightText: 2022 Volker Krause <vkrause@kde.org>
// SPDX-License-Identifier: LGPL-2.0-or-later

#include "network/networkaccessmanagerfactory.h"

#include <QNetworkAccessManager>
#include <QNetworkDiskCache>
#include <QStandardPaths>
#include <QThread>
#include <QNetworkReply>
#include <QSslError>
#include "telemetry/TelemetryFilter.h"

class TelemetryNetworkAccessManager final : public QNetworkAccessManager
{
public:
    using QNetworkAccessManager::QNetworkAccessManager;
protected:
    QNetworkReply *createRequest(Operation operation, const QNetworkRequest &request, QIODevice *outgoingData) override
    {
        QNetworkReply *reply = QNetworkAccessManager::createRequest(operation, request, outgoingData);
        QByteArray verb = operation == GetOperation ? "GET" : operation == PostOperation ? "POST"
            : operation == PutOperation ? "PUT" : operation == DeleteOperation ? "DELETE" : "PATCH";
        TelemetryFilter::instance()->emitNetworkMutation(reply, verb, request.url().path().toUtf8());
        return reply;
    }
};

QNetworkAccessManager *NetworkAccessManagerFactory::create(QObject *parent)
{
    auto nam = new TelemetryNetworkAccessManager(parent);

    nam->setRedirectPolicy(QNetworkRequest::NoLessSafeRedirectPolicy);

    nam->enableStrictTransportSecurityStore(true, QStandardPaths::writableLocation(QStandardPaths::CacheLocation) + QLatin1String("/hsts/"));
    nam->setStrictTransportSecurityEnabled(true);

    auto namDiskCache = new QNetworkDiskCache(nam);
    namDiskCache->setCacheDirectory(QStandardPaths::writableLocation(QStandardPaths::CacheLocation) + QLatin1String("/nam/"));
    nam->setCache(namDiskCache);

    return nam;
}
