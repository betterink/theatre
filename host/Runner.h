#pragma once
#include <QtCore/QJsonObject>
#include <QtCore/QString>

// Runs an installed app until it ends or the computer on the inherited socket goes away.
// self: receives this program's path
void runInstalledApp(int argc, char **argv, const QJsonObject &handoff, QString &self);
